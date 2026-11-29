import base64
import html
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout

import requests

LANGUAGES = [
    ("auto", "自动检测"),
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁体中文"),
    ("en", "英语"),
    ("ja", "日语"),
    ("ko", "韩语"),
    ("fr", "法语"),
    ("es", "西班牙语"),
    ("ru", "俄语"),
    ("de", "德语"),
    ("it", "意大利语"),
    ("pt", "葡萄牙语"),
    ("vi", "越南语"),
    ("id", "印尼语"),
    ("th", "泰语"),
    ("ms", "马来语"),
    ("ar", "阿拉伯语"),
    ("hi", "印地语"),
]

SOURCE_LANGUAGES = LANGUAGES
TARGET_LANGUAGES = LANGUAGES[1:]

BACKEND_LABELS = {
    "auto": "自动选择",
    "google_alt": "Google 备用",
    "mymemory": "MyMemory",
    "microsoft": "Microsoft Edge",
    "google": "Google",
}

GOOGLE_CODES = {
    "auto": "auto",
    "zh-CN": "zh-CN",
    "zh-TW": "zh-TW",
    "en": "en",
    "ja": "ja",
    "ko": "ko",
    "fr": "fr",
    "es": "es",
    "ru": "ru",
    "de": "de",
    "it": "it",
    "pt": "pt",
    "vi": "vi",
    "id": "id",
    "th": "th",
    "ms": "ms",
    "ar": "ar",
    "hi": "hi",
}

MICROSOFT_CODES = {
    "auto": "auto",
    "zh-CN": "zh-Hans",
    "zh-TW": "zh-Hant",
    "en": "en",
    "ja": "ja",
    "ko": "ko",
    "fr": "fr",
    "es": "es",
    "ru": "ru",
    "de": "de",
    "it": "it",
    "pt": "pt",
    "vi": "vi",
    "id": "id",
    "th": "th",
    "ms": "ms",
    "ar": "ar",
    "hi": "hi",
}

MYMEMORY_CODES = {
    "auto": "autodetect",
    "zh-CN": "zh-CN",
    "zh-TW": "zh-TW",
    "en": "en",
    "ja": "ja",
    "ko": "ko",
    "fr": "fr",
    "es": "es",
    "ru": "ru",
    "de": "de",
    "it": "it",
    "pt": "pt",
    "vi": "vi",
    "id": "id",
    "th": "th",
    "ms": "ms",
    "ar": "ar",
    "hi": "hi",
}

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
)
GOOGLE_ENDPOINT = "https://translate.google.com/translate_a/single"
GOOGLE_ALT_ENDPOINT = "https://clients5.google.com/translate_a/t"
EDGE_AUTH_URL = "https://edge.microsoft.com/translate/auth"
EDGE_ENDPOINT = "https://api-edge.cognitive.microsofttranslator.com/translate"
MYMEMORY_ENDPOINT = "https://api.mymemory.translated.net/get"

_edge_token_cache = {"value": None, "expires_at": 0.0}


def split_text(text, limit=900):
    parts = []
    current = ""
    for paragraph in str(text).split("\n"):
        while len(paragraph) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.append(paragraph[:limit])
            paragraph = paragraph[limit:]
        candidate = paragraph if not current else current + "\n" + paragraph
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = paragraph
    if current:
        parts.append(current)
    return parts or [""]


def _join_chunks(chunks):
    return "\n".join(chunk for chunk in chunks if chunk).strip()


def _google_translate(text, source, target, timeout):
    if target == "auto":
        target = "en"
    results = []
    for chunk in split_text(text):
        response = requests.get(
            GOOGLE_ENDPOINT,
            params={
                "client": "gtx",
                "dt": "t",
                "dj": "1",
                "ie": "UTF-8",
                "oe": "UTF-8",
                "sl": GOOGLE_CODES.get(source, "auto").lower(),
                "tl": GOOGLE_CODES.get(target, "en").lower(),
                "q": chunk,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        sentences = payload.get("sentences")
        if not isinstance(sentences, list):
            raise ValueError("Google 返回格式异常")
        translated = "".join(
            item.get("trans", "") for item in sentences if isinstance(item, dict)
        )
        if not translated.strip():
            raise ValueError("Google 未返回译文")
        results.append(translated)
    return _join_chunks(results)


def _google_alt_translate(text, source, target, timeout):
    if target == "auto":
        target = "en"
    results = []
    for chunk in split_text(text):
        response = requests.get(
            GOOGLE_ALT_ENDPOINT,
            params={
                "client": "dict-chrome-ex",
                "sl": GOOGLE_CODES.get(source, "auto"),
                "tl": GOOGLE_CODES.get(target, "en"),
                "q": chunk,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        translated = ""
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, str):
                    translated += item
                elif isinstance(item, list) and item:
                    translated += str(item[0])
        if not translated.strip():
            raise ValueError("Google 备用接口未返回译文")
        results.append(translated)
    return _join_chunks(results)


def _jwt_expiry(token):
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return float(data.get("exp", 0))
    except Exception:
        return 0.0


def _get_edge_token(timeout):
    now = time.time()
    if _edge_token_cache["value"] and now < _edge_token_cache["expires_at"]:
        return _edge_token_cache["value"]
    response = requests.get(EDGE_AUTH_URL, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    response.raise_for_status()
    token = response.text.strip().strip('"')
    if not token:
        raise ValueError("Microsoft Edge 令牌为空")
    expiry = _jwt_expiry(token)
    if not expiry or expiry - now < 60:
        expiry = now + 240
    _edge_token_cache["value"] = token
    _edge_token_cache["expires_at"] = expiry - 30
    return token


def _microsoft_translate(text, source, target, timeout):
    if target == "auto":
        target = "en"
    token = _get_edge_token(timeout)
    results = []
    for chunk in split_text(text):
        params = {
            "api-version": "3.0",
            "to": MICROSOFT_CODES.get(target, "en"),
        }
        if source != "auto":
            params["from"] = MICROSOFT_CODES.get(source, "auto")
        response = requests.post(
            EDGE_ENDPOINT,
            params=params,
            json=[{"Text": chunk}],
            headers={
                "User-Agent": USER_AGENT,
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
            timeout=timeout,
        )
        if response.status_code == 401:
            _edge_token_cache["value"] = None
            token = _get_edge_token(timeout)
            response = requests.post(
                EDGE_ENDPOINT,
                params=params,
                json=[{"Text": chunk}],
                headers={
                    "User-Agent": USER_AGENT,
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
                timeout=timeout,
            )
        response.raise_for_status()
        payload = response.json()
        try:
            translated = payload[0]["translations"][0]["text"]
        except (IndexError, KeyError, TypeError):
            raise ValueError("Microsoft 返回格式异常")
        results.append(translated)
    return _join_chunks(results)


def _mymemory_translate(text, source, target, timeout):
    if target == "auto":
        target = "en"
    source_code = MYMEMORY_CODES.get(source, "autodetect")
    target_code = MYMEMORY_CODES.get(target, "en")
    results = []
    for chunk in split_text(text):
        response = requests.get(
            MYMEMORY_ENDPOINT,
            params={
                "q": chunk,
                "langpair": "{}|{}".format(source_code, target_code),
            },
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        status = payload.get("responseStatus")
        if status not in (None, 200, "200"):
            raise ValueError("MyMemory 返回错误：{}".format(status))
        translated = payload.get("responseData", {}).get("translatedText", "")
        translated = html.unescape(translated or "").strip()
        lowered = translated.lower()
        if not translated or "cannot translate" in lowered or "invalid email" in lowered:
            raise ValueError("MyMemory 未返回译文")
        results.append(translated)
    return _join_chunks(results)


TRANSLATORS = {
    "google_alt": _google_alt_translate,
    "mymemory": _mymemory_translate,
    "microsoft": _microsoft_translate,
    "google": _google_translate,
}


def _translate_with_backend(name, text, source, target, timeout):
    result = TRANSLATORS[name](text, source, target, timeout).strip()
    if not result:
        raise ValueError("返回内容为空")
    return result


def translate(text, source="auto", target="zh-CN", backend="auto", timeout=6):
    text = (text or "").strip()
    if not text:
        raise ValueError("请输入要翻译的文本")
    if backend not in BACKEND_LABELS:
        backend = "auto"
    preferred = ["google_alt", "mymemory", "microsoft", "google"]
    order = preferred if backend == "auto" else [backend] + [
        name for name in preferred if name != backend
    ]

    errors = []
    pool = ThreadPoolExecutor(max_workers=len(order))
    try:
        futures = {
            pool.submit(_translate_with_backend, name, text, source, target, timeout): name
            for name in order
        }
        try:
            for future in as_completed(futures, timeout=timeout + 1):
                name = futures[future]
                try:
                    return future.result(), name
                except Exception as exc:
                    errors.append("{}: {}".format(BACKEND_LABELS[name], exc))
        except FuturesTimeout:
            errors.append("翻译请求超时")
    finally:
        pool.shutdown(wait=False)
    raise RuntimeError("\n".join(errors) or "没有可用的翻译后端")
