#!/usr/bin/env python3
import os
import sys
import threading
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


class SettingsDialog(Gtk.Dialog):
    HOTKEY_ROWS = [
        ("translate", "翻译热键"),
        ("ocr", "截图 OCR 热键"),
        ("show", "显示窗口热键"),
    ]

    def __init__(self, parent, app):
        Gtk.Dialog.__init__(self, title="设置")
        self.set_transient_for(parent)
        self.set_modal(True)
        self.set_default_size(460, 360)
        self.app = app
        self.add_buttons("取消", Gtk.ResponseType.CANCEL, "保存", Gtk.ResponseType.OK)

        content = self.get_content_area()
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        grid.set_border_width(16)
        content.pack_start(grid, True, True, 0)

        self.backend_combo = Gtk.ComboBoxText()
        for key, label in translators.BACKEND_LABELS.items():
            self.backend_combo.append(key, label)
        self.backend_combo.set_active_id(app.config.get("backend", "auto"))

        self.ocr_entry = Gtk.Entry()
        self.ocr_entry.set_text(app.config.get("ocr_lang", "chi_sim+eng"))

        self.timeout_spin = Gtk.SpinButton.new_with_range(3, 60, 1)
        self.timeout_spin.set_value(int(app.config.get("timeout", 12)))

        self.hotkey_entries = {}
        for row, (name, label) in enumerate(self.HOTKEY_ROWS):
            entry = Gtk.Entry()
            entry.set_text(app.config.get("hotkeys", {}).get(name, ""))
            self.hotkey_entries[name] = entry
            self.attach_row(grid, row, label, entry)

        self.attach_row(grid, 3, "翻译后端", self.backend_combo)
        self.attach_row(grid, 4, "OCR 语言", self.ocr_entry)
        self.attach_row(grid, 5, "网络超时（秒）", self.timeout_spin)

        note = Gtk.Label()
        note.set_markup(
            "<small>热键格式示例：Ctrl+Alt+T。Wayland 会话下全局热键不可用。</small>"
        )
        note.set_xalign(0)
        grid.attach(note, 0, 6, 2, 1)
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
                name: entry.get_text().strip()
                for name, entry in self.hotkey_entries.items()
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
            parent.set_status("已从历史记录载入")


class MainWindow(Gtk.Window):
    def __init__(self, app):
        Gtk.Window.__init__(self, title="STranslate Linux", application=app)
        self.app = app
        self.set_default_size(880, 580)
        self.set_position(Gtk.WindowPosition.CENTER)

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("STranslate Linux")
        header.set_subtitle("翻译与截图 OCR")

        history_button = Gtk.Button.new_from_icon_name(
            "accessories-dictionary-symbolic", Gtk.IconSize.BUTTON
        )
        history_button.set_tooltip_text("翻译历史")
        history_button.connect("clicked", self.on_history_clicked)
        header.pack_end(history_button)

        settings_button = Gtk.Button.new_from_icon_name(
            "preferences-system-symbolic", Gtk.IconSize.BUTTON
        )
        settings_button.set_tooltip_text("设置")
        settings_button.connect("clicked", self.on_settings_clicked)
        header.pack_end(settings_button)
        self.set_titlebar(header)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_border_width(8)

        self.source_combo = self.build_combo(translators.SOURCE_LANGUAGES, app.config["source_lang"])
        self.target_combo = self.build_combo(translators.TARGET_LANGUAGES, app.config["target_lang"])
        self.backend_combo = self.build_combo(
            [(key, label) for key, label in translators.BACKEND_LABELS.items()],
            app.config.get("backend", "auto"),
        )

        swap_button = Gtk.Button.new_from_icon_name(
            "object-flip-horizontal-symbolic", Gtk.IconSize.BUTTON
        )
        swap_button.set_tooltip_text("交换语言")
        swap_button.connect("clicked", self.on_swap_clicked)

        translate_button = Gtk.Button(label="翻译")
        translate_button.connect("clicked", self.on_translate_clicked)
        ocr_button = Gtk.Button(label="截图 OCR")
        ocr_button.connect("clicked", self.on_ocr_clicked)
        copy_button = Gtk.Button(label="复制结果")
        copy_button.connect("clicked", self.on_copy_clicked)
        clear_button = Gtk.Button(label="清空")
        clear_button.connect("clicked", self.on_clear_clicked)

        toolbar.pack_start(self.source_combo, False, False, 0)
        toolbar.pack_start(swap_button, False, False, 0)
        toolbar.pack_start(self.target_combo, False, False, 0)
        toolbar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)
        toolbar.pack_start(self.backend_combo, False, False, 0)
        toolbar.pack_start(translate_button, False, False, 0)
        toolbar.pack_start(ocr_button, False, False, 0)
        toolbar.pack_start(copy_button, False, False, 0)
        toolbar.pack_start(clear_button, False, False, 0)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_position(430)
        self.source_view = self.build_text_view(editable=True)
        self.result_view = self.build_text_view(editable=False)
        paned.pack1(self.build_editor_box("原文", self.source_view), True, False)
        paned.pack2(self.build_editor_box("译文", self.result_view), True, False)

        self.status_label = Gtk.Label(label="就绪")
        self.status_label.set_xalign(0)
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        status_box.set_border_width(6)
        status_box.pack_start(self.status_label, True, True, 0)

        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        layout.pack_start(toolbar, False, False, 0)
        layout.pack_start(paned, True, True, 0)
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

    def build_combo(self, items, active_id):
        combo = Gtk.ComboBoxText()
        for key, label in items:
            combo.append(key, label)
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
        view.set_top_margin(10)
        view.set_bottom_margin(10)
        if not editable:
            view.set_property("cursor-visible", False)
        return view

    def build_editor_box(self, title, view):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        label = Gtk.Label(label=title)
        label.set_xalign(0)
        label.set_markup("<b>{}</b>".format(title))
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(view)
        box.pack_start(label, False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        return box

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
        return self.backend_combo.get_active_id() or "auto"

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
                self.backend_combo.set_active_id(values["backend"])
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

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        self._build_tray()
        self.hotkey_manager = hotkeys.HotkeyManager(
            {
                "translate": self.translate_clipboard,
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
        if self.window is None:
            self.window = MainWindow(self)
        else:
            self.window.show()
        self.window.present()

    def toggle_window(self):
        if self.window is not None and self.window.get_visible():
            self.window.hide()
        else:
            self.show_window()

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

        def worker():
            try:
                result, used = translators.translate(text, source, target, backend, timeout)
            except Exception as exc:
                GLib.idle_add(self.set_status, "翻译失败：{}".format(exc))
                return

            def finish():
                if self.window is not None:
                    self.window.set_output_text(result)
                    label = translators.BACKEND_LABELS.get(used, used)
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
            return
        if self.window is not None:
            self.window.hide()

        def on_captured(image_path):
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

    def on_ocr_cancelled(self, message):
        self.show_window()
        self.set_status(message)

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
        if self.window is not None:
            self.window.destroy()
        self.quit()

    def _build_tray(self):
        menu = Gtk.Menu()
        self.add_menu_item(menu, "显示/隐藏窗口", lambda item: self.toggle_window())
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
    application = STranslateApplication()
    try:
        application.run(sys.argv)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
