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

KEYBINDER_MODIFIERS = {
    "Control": "<Control>",
    "Alt": "<Alt>",
    "Shift": "<Shift>",
    "Super": "<Super>",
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


def to_keybinder_accel(spec):
    modifiers, key = parse_hotkey_spec(spec)
    if not key:
        return ""
    accel = "".join(KEYBINDER_MODIFIERS[name] for name in modifiers)
    return accel + (key.lower() if len(key) == 1 else key)


class HotkeyManager:
    def __init__(self, callbacks):
        self.callbacks = callbacks
        self.hotkeys = {}
        self.mapping = {}
        self.backend = None
        self.keybinder_bindings = []
        self.thread = None
        self.stop_event = threading.Event()
        self.setup_event = threading.Event()
        self.error_message = ""

    def start(self, hotkeys):
        self.stop()
        self.error_message = ""
        self.hotkeys = dict(hotkeys or {})
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            self.error_message = WAYLAND_MESSAGE
            return False

        keybinder_error = None
        try:
            return self.start_keybinder(self.hotkeys)
        except Exception as exc:
            keybinder_error = exc
            self.cleanup_keybinder()

        self.stop_event = threading.Event()
        self.setup_event = threading.Event()
        self.thread = threading.Thread(target=self.run, args=(self.hotkeys,), daemon=True)
        self.thread.start()
        self.setup_event.wait(timeout=3)
        if self.error_message and keybinder_error is not None:
            self.error_message = "全局热键不可用：{}".format(self.error_message)
        return not self.error_message

    def configure(self, hotkeys):
        return self.start(hotkeys)

    def start_keybinder(self, hotkeys):
        import gi

        gi.require_version("Keybinder", "3.0")
        from gi.repository import Keybinder

        Keybinder.init()
        bindings = []
        try:
            for name, spec in hotkeys.items():
                callback = self.callbacks.get(name)
                accel = to_keybinder_accel(spec)
                if callback is None or not accel:
                    continue
                Keybinder.bind(accel, lambda *args, cb=callback: cb())
                bindings.append(accel)
        except Exception:
            for accel in bindings:
                try:
                    Keybinder.unbind(accel)
                except Exception:
                    pass
            raise
        self.backend = "keybinder"
        self.keybinder_bindings = bindings
        self.error_message = ""
        return True

    def cleanup_keybinder(self):
        if self.keybinder_bindings:
            try:
                from gi.repository import Keybinder

                for accel in self.keybinder_bindings:
                    try:
                        Keybinder.unbind(accel)
                    except Exception:
                        pass
            except Exception:
                pass
        self.keybinder_bindings = []

    def stop(self):
        self.stop_event.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=1)
        self.thread = None
        if self.backend == "keybinder":
            self.cleanup_keybinder()
        self.backend = None
        self.mapping = {}

    @staticmethod
    def modifier_mask(modifiers, X):
        mask = 0
        for name in modifiers:
            mask |= getattr(X, MODIFIER_CONSTANTS[name], 0)
        return mask

    @staticmethod
    def keycode(key, XK, connection):
        candidates = [key]
        if len(key) == 1:
            candidates = [key.upper(), key.lower(), key]
        for candidate in candidates:
            keysym = XK.string_to_keysym(candidate)
            if keysym:
                code = connection.keysym_to_keycode(keysym)
                if code:
                    return code
        return 0

    def run(self, hotkeys):
        import select

        from Xlib import X, XK, display

        self.backend = "xlib"
        connection = None
        grabbed = []
        try:
            connection = display.Display()
            root = connection.screen().root
            mapping = {}
            for name, spec in hotkeys.items():
                callback = self.callbacks.get(name)
                if callback is None or not str(spec or "").strip():
                    continue
                modifiers, key = parse_hotkey_spec(spec)
                mask = self.modifier_mask(modifiers, X)
                code = self.keycode(key, XK, connection)
                if not code:
                    raise ValueError("无法识别按键：{}".format(key))
                root.grab_key(code, mask, False, X.GrabModeAsync, X.GrabModeAsync)
                grabbed.append((code, mask))
                mapping[(code, mask)] = callback
            connection.sync()
            self.mapping = mapping
            self.setup_event.set()

            relevant = X.ControlMask | X.ShiftMask | X.Mod1Mask | X.Mod4Mask
            while not self.stop_event.is_set():
                ready, _, _ = select.select([connection.fileno()], [], [], 0.2)
                if not ready:
                    continue
                event = connection.next_event()
                if event.type != X.KeyPress:
                    continue
                state = event.state & relevant
                callback = mapping.get((event.detail, state))
                if callback is None:
                    continue
                try:
                    from gi.repository import GLib

                    GLib.idle_add(callback)
                except Exception:
                    callback()
        except Exception as exc:
            self.error_message = "全局热键不可用：{}".format(exc)
            self.setup_event.set()
        finally:
            if connection is not None:
                try:
                    for code, mask in grabbed:
                        connection.screen().root.ungrab_key(code, mask)
                    connection.sync()
                except Exception:
                    pass
                try:
                    connection.close()
                except Exception:
                    pass
            self.setup_event.set()
