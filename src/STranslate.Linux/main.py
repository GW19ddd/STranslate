#!/usr/bin/python3
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

try:
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3 as AppIndicator
except Exception:
    AppIndicator = None

import config
import history
import hotkeys
import ocr
import screenshot
import translators


def find_icon_path():
    here = Path(__file__).resolve().parent
    candidates = [
        here / "icons" / "stranslate-linux.png",
        here.parents[2] / "images" / "favicon.png",
        Path("/usr/share/icons/hicolor/128x128/apps/stranslate-linux.png"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def get_text_view(view):
    buffer = view.get_buffer()
    start, end = buffer.get_bounds()
    return buffer.get_text(start, end, True)


def set_text_view(view, text):
    view.get_buffer().set_text(text or "")


def style_combo_text(combo):
    # 主题可能把下拉框底色画成深色；显式设置渲染器前景色，确保文字始终为深色。
    for cell in combo.get_cells():
        if isinstance(cell, Gtk.CellRendererText):
            cell.set_property("foreground", "#1f2329")
            cell.set_property("foreground-set", True)


def show_message(parent, text, message_type=Gtk.MessageType.ERROR):
    dialog = Gtk.MessageDialog(
        parent=parent,
        flags=0,
        type=message_type,
        buttons=Gtk.ButtonsType.OK,
        message_format=text,
    )
    dialog.run()
    dialog.destroy()


def append_text_column(tree_view, title, index):
    renderer = Gtk.CellRendererText()
    renderer.set_property("ellipsize", 3)
    column = Gtk.TreeViewColumn(title, renderer, text=index)
    column.set_resizable(True)
    column.set_min_width(90)
    tree_view.append_column(column)


class HotkeyButton(Gtk.Button):
    MODIFIER_KEYS = {
        "Control_L",
        "Control_R",
        "Alt_L",
        "Alt_R",
        "Shift_L",
        "Shift_R",
        "Super_L",
        "Super_R",
    }

    def __init__(self, value=""):
        Gtk.Button.__init__(self, label=self.display(value))
        self.value = value or ""
        self.capturing = False
        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("clicked", self.begin_capture)
        self.connect("key-press-event", self.on_key_press)
        self.connect("focus-out-event", self.on_focus_out)

    def display(self, value):
        return value or "未设置（点击录制）"

    def begin_capture(self, button):
        self.capturing = True
        self.set_label("请按下快捷键...")
        self.grab_focus()

    def cancel_capture(self):
        self.capturing = False
        self.set_label(self.display(self.value))

    def clear(self):
        self.capturing = False
        self.value = ""
        self.set_label(self.display(""))

    def on_focus_out(self, widget, event):
        if self.capturing:
            self.cancel_capture()
        return False

    def on_key_press(self, widget, event):
        if not self.capturing:
            return False
        name = Gdk.keyval_name(event.keyval) or ""
        if event.keyval == Gdk.KEY_Escape:
            self.cancel_capture()
            return True
        if event.keyval == Gdk.KEY_BackSpace:
            self.clear()
            return True
        if (
            name in self.MODIFIER_KEYS
            or name.startswith("ISO_")
            or "Lock" in name
        ):
            return True

        modifiers = []
        state = event.state
        if state & Gdk.ModifierType.CONTROL_MASK:
            modifiers.append("Ctrl")
        if state & Gdk.ModifierType.MOD1_MASK:
            modifiers.append("Alt")
        if state & Gdk.ModifierType.SHIFT_MASK:
            modifiers.append("Shift")
        if state & Gdk.ModifierType.SUPER_MASK:
            modifiers.append("Super")
        key = name.upper() if len(name) == 1 else name
        self.value = "+".join(modifiers + [key])
        self.capturing = False
        self.set_label(self.display(self.value))
        return True


class SettingsDialog(Gtk.Dialog):
    HOTKEY_ROWS = [
        ("selection_translate", "划词翻译热键"),
        ("clipboard_translate", "剪贴板翻译热键"),
        ("ocr", "截图 OCR 热键"),
        ("show", "显示窗口热键"),
    ]

    def __init__(self, parent, app):
        Gtk.Dialog.__init__(self, title="设置")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(460, 396)
        self.app = app
        self.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)

        content = self.get_content_area()
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        grid.set_border_width(16)
        content.pack_start(grid, True, True, 0)

        self.backend_combo = Gtk.ComboBoxText()
        for key, label in translators.BACKEND_LABELS.items():
            self.backend_combo.append(key, label)
        style_combo_text(self.backend_combo)
        self.backend_combo.set_active_id(app.config.get("backend", "auto"))

        self.ocr_entry = Gtk.Entry()
        self.ocr_entry.set_text(app.config.get("ocr_lang", "chi_sim+eng"))

        self.timeout_spin = Gtk.SpinButton.new_with_range(3, 60, 1)
        self.timeout_spin.set_value(int(app.config.get("timeout", 12)))

        self.hotkey_buttons = {}
        for row, (name, label) in enumerate(self.HOTKEY_ROWS):
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            hotkey_button = HotkeyButton(app.config.get("hotkeys", {}).get(name, ""))
            clear_button = Gtk.Button(label="清除")
            clear_button.set_tooltip_text("禁用该热键")
            clear_button.connect(
                "clicked", lambda button, target=hotkey_button: target.clear()
            )
            box.pack_start(hotkey_button, True, True, 0)
            box.pack_start(clear_button, False, False, 0)
            self.hotkey_buttons[name] = hotkey_button
            self.attach_row(grid, row, label, box)

        self.attach_row(grid, 4, "翻译后端", self.backend_combo)
        self.attach_row(grid, 5, "OCR 语言", self.ocr_entry)
        self.attach_row(grid, 6, "网络超时（秒）", self.timeout_spin)

        note = Gtk.Label()
        note.set_markup(
            "<small>点击热键按钮后直接按下组合键；Esc 取消，Backspace 或“清除”按钮可禁用。划词翻译读取鼠标选中的文本（X11 PRIMARY），剪贴板翻译读取 Ctrl+C 复制的内容。Wayland 会话下全局热键不可用。</small>"
        )
        note.set_xalign(0)
        grid.attach(note, 0, 7, 2, 1)
        self.show_all()

    def attach_row(self, grid, row, label_text, widget):
        label = Gtk.Label(label=label_text)
        label.set_xalign(0)
        grid.attach(label, 0, row, 1, 1)
        grid.attach(widget, 1, row, 1, 1)

    def values(self):
        return {
            "backend": self.backend_combo.get_active_id() or "auto",
            "ocr_lang": self.ocr_entry.get_text().strip() or "chi_sim+eng",
            "timeout": int(self.timeout_spin.get_value()),
            "hotkeys": {
                name: button.value.strip()
                for name, button in self.hotkey_buttons.items()
            },
        }


class HistoryDialog(Gtk.Dialog):
    CLEAR_RESPONSE = 1

    def __init__(self, parent):
        Gtk.Dialog.__init__(self, title="翻译历史")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(860, 520)
        self.add_buttons("清空", self.CLEAR_RESPONSE, "关闭", Gtk.ResponseType.CLOSE)

        content = self.get_content_area()
        store = Gtk.ListStore(str, str, str, str, str, str)
        for item in history.recent(200):
            store.append(
                [
                    item["created_at"],
                    item["source_lang"],
                    item["target_lang"],
                    item["source_text"],
                    item["translated_text"],
                    item["backend"],
                ]
            )
        self.store = store
        self.tree = Gtk.TreeView(model=store)
        for index, title in enumerate(["时间", "源语言", "目标语言", "原文", "译文", "后端"]):
            append_text_column(self.tree, title, index)
        self.tree.connect("row-activated", self.on_row_activated)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(self.tree)
        content.pack_start(scrolled, True, True, 8)
        self.show_all()

    def on_row_activated(self, tree, path, column):
        model = tree.get_model()
        row = model[path]
        parent = self.get_transient_for()
        if parent is not None:
            parent.set_input_text(row[3])
            parent.set_output_text(row[4])
            parent.set_result_provider("历史记录")
            parent.set_status("已从历史记录载入")


class MainWindow(Gtk.Window):
    def __init__(self, app):
        Gtk.Window.__init__(self, title="STranslate Linux", application=app)
        self.app = app
        self.set_decorated(False)
        self.set_default_size(760, 520)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.pinned = False
        self.apply_css()

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        layout.set_border_width(14)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        top_bar.get_style_context().add_class("top-bar")
        top_bar_event = Gtk.EventBox()
        self.top_bar_event = top_bar_event
        top_bar_event.add(top_bar)
        top_bar_event.connect("button-press-event", self.on_top_bar_pressed)
        top_bar.pack_start(
            self.icon_button("view-pin-symbolic", "置顶", self.on_pin_clicked),
            False,
            False,
            0,
        )
        top_bar.pack_start(Gtk.Label(label="", hexpand=True), True, True, 0)

        top_actions = [
            ("camera-photo-symbolic", "截图 OCR", self.on_ocr_clicked),
            ("view-refresh-symbolic", "翻译", self.on_translate_clicked),
            ("accessories-dictionary-symbolic", "翻译历史", self.on_history_clicked),
            ("preferences-system-symbolic", "设置", self.on_settings_clicked),
            ("window-minimize-symbolic", "最小化", self.on_minimize_clicked),
            ("window-close-symbolic", "隐藏到后台", lambda *args: self.app.hide_to_tray()),
        ]
        for icon_name, tooltip, handler in top_actions:
            top_bar.pack_start(
                self.icon_button(icon_name, tooltip, handler), False, False, 0
            )
        layout.pack_start(top_bar_event, False, False, 0)

        self.source_combo = self.build_combo(
            translators.SOURCE_LANGUAGES, app.config["source_lang"]
        )
        self.target_combo = self.build_combo(
            translators.TARGET_LANGUAGES, app.config["target_lang"]
        )

        input_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        input_card.get_style_context().add_class("card")
        self.source_view = self.build_text_view(editable=True)
        self.source_view.connect("key-press-event", self.on_source_key_press)
        input_card.pack_start(self.build_scrolled(self.source_view), True, True, 0)
        input_card.pack_start(
            self.build_action_bar(
                [
                    ("media-playback-start-symbolic", "朗读原文", self.on_speak_source_clicked),
                    ("edit-copy-symbolic", "复制原文", self.on_copy_source_clicked),
                    ("format-justify-fill-symbolic", "切换换行", self.on_wrap_clicked),
                    ("edit-clear-symbolic", "清空", self.on_clear_clicked),
                ]
            ),
            False,
            False,
            0,
        )
        layout.pack_start(input_card, True, True, 0)

        lang_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lang_box.pack_start(self.source_combo, True, True, 0)
        swap_button = self.icon_button(
            "object-flip-horizontal-symbolic", "交换语言", self.on_swap_clicked
        )
        swap_button.get_style_context().remove_class("toolbar-button")
        swap_button.get_style_context().add_class("swap-button")
        self.swap_button = swap_button
        lang_box.pack_start(swap_button, False, False, 0)
        lang_box.pack_start(self.target_combo, True, True, 0)
        layout.pack_start(lang_box, False, False, 0)

        result_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        result_card.get_style_context().add_class("card")

        result_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        result_header.get_style_context().add_class("card-header")
        result_header.pack_start(
            Gtk.Image.new_from_icon_name(
                "applications-internet-symbolic", Gtk.IconSize.SMALL_TOOLBAR
            ),
            False,
            False,
            0,
        )
        self.provider_label = Gtk.Label(label="翻译结果")
        self.provider_label.set_xalign(0)
        self.provider_label.set_hexpand(True)
        self.provider_label.get_style_context().add_class("provider")
        self.elapsed_label = Gtk.Label(label="")
        self.elapsed_label.get_style_context().add_class("elapsed")
        self.collapse_button = self.icon_button(
            "pan-down-symbolic", "折叠或展开译文", self.on_toggle_result
        )
        result_header.pack_start(self.provider_label, True, True, 0)
        result_header.pack_start(self.elapsed_label, False, False, 0)
        result_header.pack_start(self.collapse_button, False, False, 0)
        result_card.pack_start(result_header, False, False, 0)

        self.result_revealer = Gtk.Revealer()
        self.result_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.result_revealer.set_reveal_child(True)
        result_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.result_view = self.build_text_view(editable=False)
        result_content.pack_start(self.build_scrolled(self.result_view), True, True, 0)
        result_content.pack_start(
            self.build_action_bar(
                [
                    ("media-playback-start-symbolic", "朗读译文", self.on_speak_result_clicked),
                    ("edit-copy-symbolic", "复制译文", self.on_copy_clicked),
                    ("edit-clear-symbolic", "清空译文", self.on_clear_result_clicked),
                ]
            ),
            False,
            False,
            0,
        )
        self.result_revealer.add(result_content)
        result_card.pack_start(self.result_revealer, True, True, 0)
        layout.pack_start(result_card, True, True, 0)

        self.status_label = Gtk.Label(label="就绪")
        self.status_label.set_xalign(0)
        self.status_label.get_style_context().add_class("status")
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        status_box.set_border_width(2)
        status_box.pack_start(self.status_label, True, True, 0)
        layout.pack_start(status_box, False, False, 0)
        self.add(layout)

        accelerators = Gtk.AccelGroup()
        self.add_accel_group(accelerators)
        control = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        flags = Gtk.AccelFlags.VISIBLE
        accelerators.connect(Gdk.KEY_Return, control, flags, self.on_translate_clicked)
        accelerators.connect(Gdk.KEY_o, control, flags, self.on_ocr_clicked)
        accelerators.connect(Gdk.KEY_c, control | shift, flags, self.on_copy_clicked)
        accelerators.connect(Gdk.KEY_q, control, flags, lambda *args: self.app.quit_app())

        self.connect("delete-event", self.on_delete_event)
        self.show_all()

    def apply_css(self):
        # 强制浅色主题，避免 TextView / ComboBox 继承系统的深色配色
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", False)

        css = b"""
        .window { background-color: #f7f8fa; }
        .top-bar {
            background-color: transparent;
            border: none;
            padding: 2px 4px;
        }
        .card {
            background-color: #ffffff;
            border: 1px solid #e4e7ec;
            border-radius: 12px;
            padding: 10px 12px;
        }
        .card-header {
            background-color: #ffffff;
            border: none;
            padding: 0 2px 6px 2px;
        }
        textview, textview text, textview:disabled text, scrolledwindow {
            background-color: #ffffff;
            color: #000000;
            font-size: 14px;
        }
        .toolbar-button, .card-button {
            background: transparent;
            border: none;
            border-radius: 8px;
            padding: 5px 6px;
            color: #5a6270;
            min-width: 24px;
            min-height: 24px;
        }
        .toolbar-button:hover, .card-button:hover { background-color: #eef1f5; }
        .toolbar-button:active, .card-button:active { background-color: #e2e6ec; }
        combobox, combobox button, .combo {
            background-color: #ffffff;
            background-image: none;
            box-shadow: none;
            color: #1f2329;
            border: 1px solid #e4e7ec;
            border-radius: 10px;
            padding: 6px 10px;
        }
        combobox button:hover, combobox button:active, .combo:hover, .combo:active {
            background-color: #eef1f5;
            background-image: none;
        }
        combobox cellview, combobox cellview text {
            background-color: #ffffff;
            color: #1f2329;
        }
        .swap-button {
            background-color: #ffffff;
            border: 1px solid #e4e7ec;
            border-radius: 50%;
            padding: 8px;
            margin: 0 4px;
        }
        .status { color: #98a1ad; font-size: 11px; }
        .provider { font-weight: 600; color: #2b3139; font-size: 13px; }
        .elapsed { color: #98a1ad; font-size: 12px; }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        self.get_style_context().add_class("window")

    def icon_button(self, icon_name, tooltip, handler):
        button = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
        button.set_tooltip_text(tooltip)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_focus_on_click(False)
        button.get_style_context().add_class("toolbar-button")
        button.connect("clicked", handler)
        return button

    def build_combo(self, items, active_id):
        combo = Gtk.ComboBoxText()
        combo.get_style_context().add_class("combo")
        for key, label in items:
            combo.append(key, label)
        style_combo_text(combo)
        if active_id is not None:
            combo.set_active_id(active_id)
        elif items:
            combo.set_active(0)
        return combo

    def build_text_view(self, editable):
        view = Gtk.TextView()
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_editable(editable)
        view.set_cursor_visible(editable)
        view.set_left_margin(12)
        view.set_right_margin(12)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        return view

    def build_scrolled(self, view):
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(view)
        return scrolled

    def build_action_bar(self, actions):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        for icon_name, tooltip, handler in actions:
            button = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
            button.set_tooltip_text(tooltip)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.get_style_context().add_class("card-button")
            button.connect("clicked", handler)
            box.pack_start(button, False, False, 0)
        return box

    def on_pin_clicked(self, button):
        self.pinned = not self.pinned
        self.set_keep_above(self.pinned)
        self.set_status("已置顶" if self.pinned else "已取消置顶")

    def on_minimize_clicked(self, button):
        self.iconify()

    def on_top_bar_pressed(self, widget, event):
        if event.button == 1:
            self.begin_move_drag(
                event.button, int(event.x_root), int(event.y_root), event.time
            )
        return True

    def on_wrap_clicked(self, button):
        current = self.source_view.get_wrap_mode()
        new_mode = (
            Gtk.WrapMode.NONE
            if current == Gtk.WrapMode.WORD_CHAR
            else Gtk.WrapMode.WORD_CHAR
        )
        self.source_view.set_wrap_mode(new_mode)
        self.result_view.set_wrap_mode(new_mode)
        self.set_status("已切换自动换行")

    def on_toggle_result(self, button):
        revealed = self.result_revealer.get_reveal_child()
        self.result_revealer.set_reveal_child(not revealed)
        icon_name = "pan-up-symbolic" if revealed else "pan-down-symbolic"
        button.set_image(
            Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
        )

    def speak(self, text):
        text = (text or "").strip()
        if not text:
            self.set_status("没有可朗读的文本")
            return
        for program in ("spd-say", "espeak"):
            if shutil.which(program):
                subprocess.Popen(
                    [program, text],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.set_status("已开始朗读")
                return
        self.set_status("未安装语音工具，可执行：sudo apt install espeak")

    def on_speak_source_clicked(self, button):
        self.speak(self.get_input_text())

    def on_copy_source_clicked(self, button):
        text = self.get_input_text()
        if not text.strip():
            self.set_status("原文为空，无法复制")
            return
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        self.set_status("原文已复制到剪贴板")

    def on_speak_result_clicked(self, button):
        self.speak(get_text_view(self.result_view))

    def on_clear_result_clicked(self, button):
        self.set_output_text("")
        self.set_result_provider("翻译结果")
        self.set_status("译文已清空")

    def set_result_provider(self, provider, elapsed=None):
        self.provider_label.set_label(provider or "翻译结果")
        self.elapsed_label.set_label(
            "{:.2f}".format(elapsed) if elapsed is not None else ""
        )

    def on_delete_event(self, widget, event):
        if self.app.quitting:
            return False
        self.hide()
        return True

    def get_input_text(self):
        return get_text_view(self.source_view)

    def set_input_text(self, text):
        set_text_view(self.source_view, text)

    def set_output_text(self, text):
        set_text_view(self.result_view, text)

    def set_status(self, text):
        self.status_label.set_label(text)

    def current_source(self):
        return self.source_combo.get_active_id() or "auto"

    def current_target(self):
        return self.target_combo.get_active_id() or "zh-CN"

    def current_backend(self):
        return self.app.config.get("backend", "auto")

    def on_source_key_press(self, view, event):
        if event.keyval not in (
            Gdk.KEY_Return,
            Gdk.KEY_KP_Enter,
            Gdk.KEY_ISO_Enter,
        ):
            return False
        if event.state & Gdk.ModifierType.SHIFT_MASK:
            return False
        buffer = view.get_buffer()
        mark = buffer.create_mark(
            None, buffer.get_iter_at_mark(buffer.get_insert()), True
        )

        def translate_after_input():
            # 输入法在默认处理阶段提交预编辑文本；若回车未被输入法
            # 消费，默认处理会插入换行符，这里需要移除后再翻译
            try:
                start = buffer.get_iter_at_mark(mark)
                end = start.copy()
                if end.forward_char() and buffer.get_text(start, end, True) == "\n":
                    buffer.delete(start, end)
                buffer.delete_mark(mark)
            finally:
                self.on_translate_clicked()
            return False

        # 不拦截回车事件，让输入法（如中文拼音）先提交预编辑，
        # 再在主循环空闲时以完整文本触发翻译
        GLib.idle_add(translate_after_input)
        return False

    def on_translate_clicked(self, *args):
        self.app.translate_text(
            self.get_input_text(),
            source=self.current_source(),
            target=self.current_target(),
            backend=self.current_backend(),
        )

    def on_ocr_clicked(self, *args):
        self.app.start_ocr()

    def on_copy_clicked(self, *args):
        text = get_text_view(self.result_view)
        if not text.strip():
            self.set_status("译文为空，无法复制")
            return
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        self.set_status("译文已复制到剪贴板")

    def on_clear_clicked(self, *args):
        self.set_input_text("")
        self.set_output_text("")
        self.set_result_provider("翻译结果")
        self.set_status("已清空")

    def on_swap_clicked(self, *args):
        source = self.current_source()
        target = self.current_target()
        if source == "auto":
            source = "en"
        self.source_combo.set_active_id(target)
        self.target_combo.set_active_id(source)
        self.set_input_text(get_text_view(self.result_view))
        self.set_output_text("")
        self.set_status("已交换源语言和目标语言")

    def on_settings_clicked(self, *args):
        dialog = SettingsDialog(self, self.app)
        response = dialog.run()
        if response == Gtk.ResponseType.OK:
            values = dialog.values()
            try:
                for spec in values["hotkeys"].values():
                    hotkeys.parse_hotkey_spec(spec)
            except ValueError as exc:
                show_message(self, "热键格式错误：{}".format(exc))
            else:
                self.app.config.update(values)
                config.save_config(self.app.config)
                self.app.hotkey_manager.configure(self.app.config["hotkeys"])
                error = self.app.hotkey_manager.error_message
                self.set_status("设置已保存" + ("；" + error if error else ""))
        dialog.destroy()

    def on_history_clicked(self, *args):
        dialog = HistoryDialog(self)
        response = dialog.run()
        if response == HistoryDialog.CLEAR_RESPONSE:
            confirm = Gtk.MessageDialog(
                parent=self,
                flags=0,
                type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.YES_NO,
                message_format="确定清空全部翻译历史吗？",
            )
            if confirm.run() == Gtk.ResponseType.YES:
                history.clear()
                self.set_status("历史记录已清空")
            confirm.destroy()
        dialog.destroy()


class STranslateApplication(Gtk.Application):
    def __init__(self):
        Gtk.Application.__init__(
            self,
            application_id="com.stranslate.linux",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.config = config.load_config()
        self.window = None
        self.quitting = False
        self.hotkey_manager = None
        self.tray_available = False
        self.indicator = None
        self.status_icon = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        self._build_tray()
        self.hotkey_manager = hotkeys.HotkeyManager(
            {
                "selection_translate": self.translate_selection,
                "clipboard_translate": self.translate_clipboard,
                "ocr": self.start_ocr,
                "show": self.toggle_window,
            }
        )
        self.hotkey_manager.configure(self.config.get("hotkeys", {}))
        if self.hotkey_manager.error_message:
            GLib.idle_add(self.set_status, self.hotkey_manager.error_message)
        else:
            GLib.idle_add(self.set_status, "就绪；全局热键已启用")

    def do_activate(self):
        self.show_window()
        if self.hotkey_manager is not None and self.hotkey_manager.error_message:
            self.set_status(self.hotkey_manager.error_message)
        else:
            self.set_status("就绪；全局热键已启用")

    def set_status(self, text):
        if self.window is not None:
            self.window.set_status(text)

    def show_window(self):
        # 已销毁的窗口对象不能再次 show，否则只会得到一片空白窗口
        if self.window is None or not self.get_window_is_alive():
            self.window = MainWindow(self)
        else:
            self.window.show()
        self.window.present()

    def get_window_is_alive(self):
        try:
            return self.window.get_visible() or self.window.get_realized()
        except Exception:
            return False

    def toggle_window(self):
        if self.window is not None and self.window.get_visible():
            self.window.hide()
        else:
            self.show_window()

    def hide_to_tray(self):
        if self.window is None or not self.window.get_visible():
            return
        if not self.tray_available:
            self.set_status("托盘不可用，无法隐藏到后台")
            return
        self.window.hide()

    def translate_selection(self):
        """划词翻译：读取 X11 PRIMARY 里当前鼠标选中的文本并弹出窗口翻译。"""
        try:
            primary = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY)
            text = primary.wait_for_text()
        except Exception:
            text = None
        if not text or not text.strip():
            self.set_status("没有选中的文本，请先用鼠标选中要翻译的内容")
            self.show_window()
            return
        self.translate_text(text, show_window=True, fill_source=True)

    def translate_clipboard(self):
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = clipboard.wait_for_text()
        if not text or not text.strip():
            self.set_status("剪贴板中没有文本")
            self.show_window()
            return
        self.translate_text(text, show_window=True, fill_source=True)

    def translate_text(
        self,
        text,
        source=None,
        target=None,
        backend=None,
        show_window=False,
        fill_source=False,
    ):
        text = (text or "").strip()
        if not text:
            self.set_status("没有可翻译的文本")
            return
        if show_window:
            self.show_window()
        if fill_source and self.window is not None:
            self.window.set_input_text(text)

        source = source or self.config.get("source_lang", "auto")
        target = target or self.config.get("target_lang", "zh-CN")
        backend = backend or self.config.get("backend", "auto")
        timeout = int(self.config.get("timeout", 12))
        self.set_status("正在翻译...")
        if self.window is not None:
            GLib.idle_add(self.window.set_result_provider, "正在翻译...")
        started_at = time.monotonic()

        def worker():
            try:
                result, used = translators.translate(text, source, target, backend, timeout)
            except Exception as exc:
                message = "翻译失败：{}".format(exc)
                GLib.idle_add(self.set_status, message)
                if self.window is not None:
                    GLib.idle_add(self.window.set_result_provider, "翻译失败")
                    GLib.idle_add(show_message, self.window, message)
                return
            elapsed = time.monotonic() - started_at

            def finish():
                if self.window is not None:
                    self.window.set_output_text(result)
                    label = translators.BACKEND_LABELS.get(used, used)
                    self.window.set_result_provider(label, elapsed)
                    self.window.set_status("翻译完成（{}）".format(label))
                try:
                    history.add(source, target, text, result, used)
                except Exception:
                    pass
                return False

            GLib.idle_add(finish)

        threading.Thread(target=worker, daemon=True).start()

    def start_ocr(self):
        if not screenshot.capture_supported():
            self.show_window()
            self.set_status(screenshot.WAYLAND_MESSAGE)
            if self.window is not None:
                show_message(self.window, screenshot.WAYLAND_MESSAGE)
            return
        if self.window is not None:
            self.window.hide()

        def on_captured(image_path):
            self.save_last_capture(image_path)

            def worker():
                try:
                    text = ocr.recognize(image_path, self.config.get("ocr_lang", "chi_sim+eng"))
                except Exception as exc:
                    GLib.idle_add(self.on_ocr_failed, image_path, "OCR 失败：{}".format(exc))
                    return

                def finish():
                    self.remove_temp_image(image_path)
                    self.show_window()
                    self.window.set_input_text(text)
                    return False

                GLib.idle_add(finish)
                self.translate_text(text)

            threading.Thread(target=worker, daemon=True).start()

        def on_cancelled(message):
            GLib.idle_add(self.on_ocr_cancelled, message)

        def on_error(message):
            GLib.idle_add(self.on_ocr_cancelled, message)

        screenshot.select_region(on_captured, on_cancelled, on_error)

    def on_ocr_failed(self, image_path, message):
        self.remove_temp_image(image_path)
        self.show_window()
        self.set_status(message)
        if self.window is not None:
            show_message(self.window, message)

    def on_ocr_cancelled(self, message):
        self.show_window()
        self.set_status(message)

    def save_last_capture(self, image_path):
        if not image_path:
            return
        try:
            data_dir = Path(
                os.environ.get(
                    "XDG_DATA_HOME", str(Path.home() / ".local" / "share")
                )
            ) / "stranslate-linux"
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(image_path, str(data_dir / "last_capture.png"))
        except Exception:
            pass

    def remove_temp_image(self, image_path):
        if not image_path:
            return
        try:
            os.unlink(image_path)
        except OSError:
            pass

    def quit_app(self):
        self.quitting = True
        if self.hotkey_manager is not None:
            self.hotkey_manager.stop()
            self.hotkey_manager = None

        # 必须先移除托盘图标，否则进程退出后图标会残留在系统托盘
        if self.indicator is not None:
            try:
                self.indicator.set_status(AppIndicator.IndicatorStatus.PASSIVE)
            except Exception:
                pass
            self.indicator = None
        if self.status_icon is not None:
            try:
                self.status_icon.set_visible(False)
            except Exception:
                pass
            self.status_icon = None

        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None

        self.tray_available = False
        self.release()  # 对应 do_startup 里的 hold()
        self.quit()

    def _build_tray(self):
        menu = Gtk.Menu()
        self.add_menu_item(menu, "显示/隐藏窗口", lambda item: self.toggle_window())
        self.add_menu_item(menu, "翻译选中文本", lambda item: self.translate_selection())
        self.add_menu_item(menu, "翻译剪贴板", lambda item: self.translate_clipboard())
        self.add_menu_item(menu, "截图 OCR", lambda item: self.start_ocr())
        self.add_menu_item(menu, "翻译历史", lambda item: self.show_history_from_tray())
        self.add_menu_item(menu, "设置", lambda item: self.show_settings_from_tray())
        menu.append(Gtk.SeparatorMenuItem())
        self.add_menu_item(menu, "退出", lambda item: self.quit_app())
        menu.show_all()
        self.tray_menu = menu

        icon_path = find_icon_path()
        if AppIndicator is not None:
            try:
                self.indicator = AppIndicator.Indicator.new(
                    "stranslate-linux",
                    icon_path or "accessories-dictionary",
                    AppIndicator.IndicatorCategory.APPLICATION_STATUS,
                )
                self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
                self.indicator.set_menu(menu)
                self.tray_available = True
                return
            except Exception:
                pass
        try:
            if icon_path:
                self.status_icon = Gtk.StatusIcon.new_from_file(icon_path)
            else:
                self.status_icon = Gtk.StatusIcon.new_from_icon_name("accessories-dictionary")
            self.status_icon.connect(
                "popup-menu",
                lambda icon, button, timestamp: menu.popup(
                    None, None, None, None, button, timestamp
                ),
            )
            self.status_icon.connect("activate", lambda icon: self.toggle_window())
            self.tray_available = True
        except Exception:
            pass

    def add_menu_item(self, menu, label, callback):
        item = Gtk.MenuItem.new_with_label(label)
        item.connect("activate", callback)
        menu.append(item)

    def show_history_from_tray(self):
        self.show_window()
        self.window.on_history_clicked()

    def show_settings_from_tray(self):
        self.show_window()
        self.window.on_settings_clicked()


def main():
    # 让桌面通知/系统菜单显示应用名，而不是脚本文件名 main.py
    GLib.set_application_name("STranslate Linux")
    GLib.set_prgname("stranslate-linux")
    application = STranslateApplication()
    try:
        application.run(sys.argv)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
