import os
import re
import shutil
import subprocess

TESSERACT_MISSING = "未安装 tesseract，请执行：sudo apt install tesseract-ocr tesseract-ocr-chi-sim"
LANGUAGE_MISSING = "缺少 OCR 语言包，请执行：sudo apt install tesseract-ocr-chi-sim"
PSM_MODES = [3, 6, 11]


def is_available():
    return shutil.which("tesseract") is not None


def available_languages():
    if not is_available():
        return set()
    try:
        process = subprocess.run(
            ["tesseract", "--list-langs"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=10,
        )
    except Exception:
        return set()
    output = process.stdout.decode("utf-8", "replace")
    languages = set()
    for line in output.splitlines()[1:]:
        name = line.strip()
        if name and not name.startswith("List of"):
            languages.add(name)
    return languages


def clean_text(text):
    text = (text or "").replace("\ufeff", "").replace("\u200b", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    lines = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def quality(text):
    """给 OCR 候选打分。中文字符是强信号：中文图片的正确结果必然含中文，
    而用英文模型误识别中文会得到大量无意义的拉丁字母碎片。"""
    if not text:
        return -1.0
    chars = [char for char in text if not char.isspace()]
    if not chars:
        return -1.0
    good = 0
    cjk = 0
    for char in chars:
        if "\u3400" <= char <= "\u9fff":
            cjk += 1
            good += 1
        elif char.isalnum() or char in "，。！？,.!?;:：（）()[]{}“”\"'/\\-+=—":
            good += 1
    score = good / len(chars)
    # 中文占比越高，越可能是正确的中文识别结果
    score += cjk / len(chars)
    # 纯英文结果如果全是短碎片词，基本是中文被误识别成拉丁字母的乱码
    if cjk == 0:
        words = re.findall(r"[A-Za-z]+", text)
        if len(words) >= 3:
            short_ratio = sum(1 for word in words if len(word) <= 3) / len(words)
            if short_ratio > 0.5:
                score -= 0.4
    return score


def run_tesseract(image_path, language, psm, timeout):
    environment = os.environ.copy()
    environment["LC_ALL"] = "C.UTF-8"
    command = [
        "tesseract",
        str(image_path),
        "stdout",
        "-l",
        language,
        "--oem",
        "3",
        "--psm",
        str(psm),
    ]
    try:
        process = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=environment,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("OCR 超时，请重试或缩小截图区域")
    if process.returncode != 0:
        detail = process.stderr.decode("utf-8", "replace").strip()
        if "Failed loading language" in detail:
            raise RuntimeError(LANGUAGE_MISSING)
        raise RuntimeError(detail or "tesseract 识别失败")
    return clean_text(process.stdout.decode("utf-8", "replace"))


def recognize(image_path, language="chi_sim+eng", timeout=60):
    if not is_available():
        raise RuntimeError(TESSERACT_MISSING)
    languages = available_languages()
    requested = [item for item in str(language or "").split("+") if item]
    missing = [item for item in requested if item not in languages]
    if missing:
        raise RuntimeError(LANGUAGE_MISSING)

    combinations = []
    for candidate in (language, "chi_sim+eng", "eng"):
        if not candidate:
            continue
        parts = [item for item in str(candidate).split("+") if item]
        if all(item in languages for item in parts) and candidate not in combinations:
            combinations.append(candidate)
    if not combinations:
        raise RuntimeError(LANGUAGE_MISSING)

    candidates = []
    for combo in combinations:
        for psm in PSM_MODES:
            try:
                text = run_tesseract(image_path, combo, psm, timeout)
            except RuntimeError:
                continue
            if text:
                candidates.append((quality(text), len(text), text))

    if not candidates:
        raise RuntimeError("未识别到文字，请确认截图区域包含清晰文字")
    # 先按质量、再按长度降序；旧代码用 -len 配合 reverse=True，反而选中了最短的乱码
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]
