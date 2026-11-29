import os
import threading

MODIFIER_ALIASES = {
    "ctrl": "Control",
    "control": "Control",
    "alt": "Alt",
    "shift": "Shift",
    "super": "Super",
    "win": "Super",
}

MODIFIER_CONSTANTS = {
    "Control": "ControlMask",
    "Alt": "Mod1Mask",
    "Shift": "ShiftMask",
    "Super": "Mod4Mask",
}

WAYLAND_MESSAGE = "Wayland 会话不支持全局热键，窗体内部快捷键仍可使用"


def parse_hotkey_spec(spec):
    spec = str(spec or "").strip()
    if not spec:
        return [], ""
    parts = [part.strip() for part in spec.replace("-", "+").split("+") if part.strip()]
    if not parts:
        return [], ""
    key = parts[-1]
    modifiers = []
    for part in parts[:-1]:
        canonical = MODIFIER_ALIASES.get(part.lower())
        if canonical is None:
            raise ValueError("不支持的修饰键：{}".format(part))
        if canonical not in modifiers:
            modifiers.append(canonical)
    return modifiers, key


class HotkeyManager:
    def __init__(self, callbacks):
        self.callbacks = callbacks
        self.hotkeys = {}
        self.mapping = {}
        self.display = None
        self.root = None
        self.thread = None
        self.stop_event = threading.Event()
        self.error_message = ""

    def start(self, hotkeys):
        self.stop()
        self.error_message = ""
        self.hotkeys = dict(hotkeys or {})
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            self.error_message = WAYLAND_MESSAGE
            return False
        try:
            from Xlib import X, XK, display

            self.display = display.Display()
            self.root = self.display.screen().root
            self.mapping = {}
            for name, spec in self.hotkeys.items():
                callback = self.callbacks.get(name)
                if callback is None or not str(spec or "").strip():
                    continue
                modifiers, key = parse_hotkey_spec(spec)
                mask = self.modifier_mask(modifiers, X)
                keycode = self.keycode(key, XK)
                if not keycode:
                    raise ValueError("无法识别按键：{}".format(key))
                self.mapping[(keycode, mask)] = callback
                self.root.grab_key(
                    keycode,
                    mask,
                    False,
                    X.GrabModeAsync,
                    X.GrabModeAsync,
                )
            self.display.sync()
        except Exception as exc:
            self.error_message = "全局热键不可用：{}".format(exc)
            self.stop()
            return False

        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return True

    def configure(self, hotkeys):
        return self.start(hotkeys)

    def stop(self):
        self.stop_event.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=1)
        self.thread = None
        if self.display is not None:
            try:
                for keycode, mask in self.mapping:
                    self.root.ungrab_key(keycode, mask)
                self.display.sync()
            except Exception:
                pass
            try:
                self.display.close()
            except Exception:
                pass
        self.display = None
        self.root = None
        self.mapping = {}

    def modifier_mask(self, modifiers, X):
        mask = 0
        for name in modifiers:
            constant = getattr(X, MODIFIER_CONSTANTS[name], 0)
            mask |= constant
        return mask

    def keycode(self, key, XK):
        candidates = [key]
        if len(key) == 1:
            candidates = [key.upper(), key.lower(), key]
        for candidate in candidates:
            keysym = XK.string_to_keysym(candidate)
            if keysym:
                code = self.display.keysym_to_keycode(keysym)
                if code:
                    return code
        return 0

    def run(self):
        from Xlib import X

        relevant = X.ControlMask | X.ShiftMask | X.Mod1Mask | X.Mod4Mask
        while not self.stop_event.is_set():
            try:
                event = self.display.next_event()
            except Exception:
                break
            if event.type != X.KeyPress:
                continue
            state = event.state & relevant
            callback = self.mapping.get((event.detail, state))
            if callback is None:
                continue
            try:
                from gi.repository import GLib

                GLib.idle_add(callback)
            except Exception:
                callback()
