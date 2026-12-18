import copy
import json
import os
import tempfile
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "stranslate-linux"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    "source_lang": "auto",
    "target_lang": "zh-CN",
    "backend": "auto",
    "ocr_lang": "chi_sim+eng",
    "timeout": 6,
    "hotkeys": {
        "selection_translate": "Alt+D",
        "clipboard_translate": "Alt+Shift+D",
        "ocr": "Ctrl+Alt+O",
        "show": "Ctrl+Alt+S",
    },
}


def load_config():
    data = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}

    config = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in data.items():
        if key == "hotkeys" and isinstance(value, dict):
            config["hotkeys"].update(value)
        elif key in config:
            config[key] = value

    stored_hotkeys = data.get("hotkeys", {})
    migrated = False
    if isinstance(stored_hotkeys, dict) and "translate" in stored_hotkeys:
        config["hotkeys"].pop("translate", None)
        migrated = True

    def normalize(spec):
        return str(spec or "").replace(" ", "").lower()

    # 旧版 Alt+D 绑定剪贴板翻译，新版 Alt+D 改为划词翻译。
    # 若迁移后两个热键相同（来自旧配置的手工值），把剪贴板翻译改到新默认值，
    # 避免同一个组合键被两个动作同时占用。
    if normalize(config["hotkeys"].get("selection_translate")) == normalize(
        config["hotkeys"].get("clipboard_translate")
    ):
        config["hotkeys"]["clipboard_translate"] = DEFAULT_CONFIG["hotkeys"][
            "clipboard_translate"
        ]
        migrated = True
    if not config["hotkeys"].get("selection_translate"):
        config["hotkeys"]["selection_translate"] = DEFAULT_CONFIG["hotkeys"][
            "selection_translate"
        ]
        migrated = True
    if not config["hotkeys"].get("clipboard_translate"):
        config["hotkeys"]["clipboard_translate"] = DEFAULT_CONFIG["hotkeys"][
            "clipboard_translate"
        ]
        migrated = True
    timeout = config.get("timeout")
    if not isinstance(timeout, (int, float)) or timeout < 3 or timeout > 8:
        config["timeout"] = DEFAULT_CONFIG["timeout"]
        migrated = True
    if migrated:
        save_config(config)
    return config


def save_config(config):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="config-", suffix=".json", dir=str(CONFIG_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, str(CONFIG_FILE))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
