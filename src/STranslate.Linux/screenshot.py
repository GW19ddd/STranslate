import os
import tempfile

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk


WAYLAND_MESSAGE = "Wayland 会话不支持全局截图，请切换到“Ubuntu on Xorg”后重试"


def capture_supported():
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return False
    try:
        return Gdk.get_default_root_window() is not None
    except Exception:
        return False


class RegionSelector(Gtk.Window):
    def __init__(self, on_captured, on_cancelled=None, on_error=None):
        Gtk.Window.__init__(self, type=Gtk.WindowType.TOPLEVEL)
        self.on_captured = on_captured
        self.on_cancelled = on_cancelled
        self.on_error = on_error
        self.dragging = False
        self.start = (0, 0)
        self.end = (0, 0)

        self.set_title("选择截图区域")
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_MOTION_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.KEY_PRESS_MASK
        )
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        self.area = Gtk.DrawingArea()
        self.area.set_app_paintable(True)
        self.area.set_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_MOTION_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
        )
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_button_press)
        self.area.connect("motion-notify-event", self.on_motion)
        self.area.connect("button-release-event", self.on_button_release)
        self.add(self.area)

        self.connect("realize", self.on_realize)
        self.connect("key-press-event", self.on_key_press)
        self.fullscreen()
        self.show_all()
        self.grab_focus()

    def on_realize(self, window):
        window = self.get_window()
        if window is not None:
            transparent = Gdk.RGBA()
            transparent.red = 0.0
            transparent.green = 0.0
            transparent.blue = 0.0
            transparent.alpha = 0.0
            window.set_background_rgba(transparent)

    def on_draw(self, widget, cr):
        allocation = self.get_allocation()
        width = allocation.width
        height = allocation.height
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.35)
        cr.rectangle(0, 0, width, height)
        cr.fill()

        x1, y1, x2, y2 = self.rectangle()
        if x2 > x1 and y2 > y1:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.12)
            cr.rectangle(x1, y1, x2 - x1, y2 - y1)
            cr.fill()
            cr.set_source_rgb(1.0, 1.0, 1.0)
            cr.set_line_width(2)
            cr.rectangle(x1, y1, x2 - x1, y2 - y1)
            cr.stroke()
        return False

    def rectangle(self):
        x1 = max(0, min(int(self.start[0]), int(self.end[0])))
        y1 = max(0, min(int(self.start[1]), int(self.end[1])))
        x2 = max(x1, max(int(self.start[0]), int(self.end[0])))
        y2 = max(y1, max(int(self.start[1]), int(self.end[1])))
        return x1, y1, x2, y2

    def on_button_press(self, widget, event):
        if event.button != 1:
            return False
        self.dragging = True
        self.start = (event.x, event.y)
        self.end = (event.x, event.y)
        self.area.queue_draw()
        return True

    def on_motion(self, widget, event):
        if not self.dragging:
            return False
        self.end = (event.x, event.y)
        self.area.queue_draw()
        return True

    def on_button_release(self, widget, event):
        if event.button != 1 or not self.dragging:
            return False
        self.dragging = False
        self.end = (event.x, event.y)
        x1, y1, x2, y2 = self.rectangle()
        if x2 - x1 < 5 or y2 - y1 < 5:
            self.cancel("截图区域太小，已取消")
            return True
        self.hide()
        while Gtk.events_pending():
            Gtk.main_iteration()
        GLib.timeout_add(150, self.capture, x1, y1, x2 - x1, y2 - y1)
        return True

    def on_key_press(self, widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.cancel("已取消截图")
            return True
        return False

    def cancel(self, message):
        callback = self.on_cancelled
        self.destroy()
        if callback:
            callback(message)

    def capture(self, x, y, width, height):
        try:
            window = self.area.get_window() or self.get_window()
            x, y, width, height = root_rectangle(window, x, y, width, height)
            path = capture_region(x, y, width, height)
        except Exception as exc:
            callback = self.on_error
            self.destroy()
            if callback:
                callback("截图失败：{}".format(exc))
        else:
            self.destroy()
            self.on_captured(path)
        return False


def root_rectangle(window, x, y, width, height):
    """把选区窗口坐标转换成根窗口坐标，兼容双显示器不同原点。"""
    if window is None or not hasattr(window, "get_root_coords"):
        return x, y, width, height
    root_x, root_y = window.get_root_coords(int(x), int(y))
    end_x, end_y = window.get_root_coords(int(x + width), int(y + height))
    return root_x, root_y, end_x - root_x, end_y - root_y


def capture_region(x, y, width, height):
    root = Gdk.get_default_root_window()
    if root is None:
        raise RuntimeError("无法访问 X11 根窗口")
    pixbuf = Gdk.pixbuf_get_from_window(root, x, y, width, height)
    if pixbuf is None:
        raise RuntimeError("截图失败")
    handle, path = tempfile.mkstemp(prefix="stranslate-shot-", suffix=".png")
    os.close(handle)
    pixbuf.savev(path, "png", [], [])
    return path


def select_region(on_captured, on_cancelled=None, on_error=None):
    if not capture_supported():
        if on_error:
            on_error(WAYLAND_MESSAGE)
        return None
    return RegionSelector(on_captured, on_cancelled, on_error)
