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


def pointer_position():
    """返回指针在根窗口坐标系中的位置，失败时返回 None。"""
    display = Gdk.Display.get_default()
    if display is None:
        return None
    try:
        pointer = display.get_default_seat().get_pointer()
        position = pointer.get_position()
    except Exception:
        return None
    if position is None:
        return None
    if len(position) == 3:
        _, x, y = position
    else:
        x, y = position
    try:
        return int(x), int(y)
    except (TypeError, ValueError):
        return None


def monitor_rect_at(x, y, monitors):
    """在显示器矩形列表中找出包含 (x, y) 的矩形，找不到时返回 None。"""
    for rect in monitors:
        left, top, width, height = rect
        if left <= x < left + width and top <= y < top + height:
            return rect
    return None


def pointer_monitor_rect():
    """返回指针所在显示器的 (x, y, width, height)，无法判断时返回 None。"""
    display = Gdk.Display.get_default()
    if display is None:
        return None
    position = pointer_position()
    if position is None:
        return None
    monitor = None
    try:
        monitor = display.get_monitor_at_point(position[0], position[1])
    except Exception:
        monitor = None
    if monitor is not None:
        geometry = monitor.get_geometry()
        return geometry.x, geometry.y, geometry.width, geometry.height
    rects = []
    try:
        for index in range(display.get_n_monitors()):
            geometry = display.get_monitor(index).get_geometry()
            rects.append((geometry.x, geometry.y, geometry.width, geometry.height))
    except Exception:
        return None
    return monitor_rect_at(position[0], position[1], rects)


def virtual_desktop_rect():
    """返回整个虚拟桌面（所有显示器）的矩形 (0, 0, width, height)。"""
    root = Gdk.get_default_root_window()
    if root is None:
        return None
    width = root.get_width()
    height = root.get_height()
    if width <= 0 or height <= 0:
        return None
    return 0, 0, width, height


def place_on_pointer_monitor(window):
    """把选区窗口放到指针所在显示器并铺满，避免多屏时只能选主屏区域。"""
    rect = pointer_monitor_rect()
    if rect is None:
        window.set_size_request(-1, -1)
        window.fullscreen()
        return None
    x, y, _width, _height = rect
    window.set_size_request(-1, -1)
    window.move(x, y)
    window.fullscreen()
    return rect


def place_on_rect(window, rect):
    """把选区窗口放到指定矩形并铺满该区域。"""
    x, y, width, height = rect
    window.set_size_request(width, height)
    window.move(x, y)
    return rect


def window_covers(window, rect):
    """检查窗口实际几何是否已经覆盖目标矩形。"""
    gdk_window = window.get_window()
    if gdk_window is None:
        return False
    geometry = gdk_window.get_geometry()
    x, y, width, height = rect
    return (
        geometry.x <= x
        and geometry.y <= y
        and geometry.width >= width
        and geometry.height >= height
    )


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
        self.desktop_rect = virtual_desktop_rect()
        if self.desktop_rect is not None:
            place_on_rect(self, self.desktop_rect)
        else:
            place_on_pointer_monitor(self)
        self.show_all()
        self.grab_focus()
        self.check_id = GLib.timeout_add(120, self.check_coverage)

    def check_coverage(self):
        """跨屏窗口被 WM 拒绝时，降级为指针所在显示器的全屏选区。"""
        self.check_id = None
        if self.desktop_rect is None:
            return False
        if window_covers(self, self.desktop_rect):
            return False
        self.desktop_rect = None
        place_on_pointer_monitor(self)
        return False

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
