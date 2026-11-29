import shutil
import subprocess

TESSERACT_MISSING = "未安装 tesseract，请执行：sudo apt install tesseract-ocr tesseract-ocr-chi-sim"


def is_available():
    return shutil.which("tesseract") is not None


def recognize(image_path, language="chi_sim+eng", timeout=60):
    if not is_available():
        raise RuntimeError(TESSERACT_MISSING)
    command = ["tesseract", str(image_path), "stdout", "-l", language, "--psm", "6"]
    try:
        process = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("OCR 超时，请重试或缩小截图区域")
    if process.returncode != 0:
        detail = process.stderr.decode("utf-8", "replace").strip()
        if "Failed loading language" in detail:
            raise RuntimeError("缺少 OCR 语言包，请执行：sudo apt install tesseract-ocr-chi-sim")
        raise RuntimeError(detail or "tesseract 识别失败")
    text = process.stdout.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError("未识别到文字，请确认截图区域包含清晰文字")
    return text
