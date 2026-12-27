#!/usr/bin/env python3
# ruler.py - the ruler above the page: margins and tab stops
import json
from gi.repository import Gtk, Gdk, GLib, Gio, Graphene, Gsk, Pango, GObject

import page_layout

TAB_TYPES = ["left", "center", "right"]
TAB_NAMES = {"left": "Left tab", "center": "Center tab", "right": "Right tab"}

HEIGHT = 26
BAND_TOP = 5            # the light band that stands for the paper
BAND_BOTTOM = 21
REMOVE_DISTANCE = 18    # px a tab stop must be dragged off the ruler to remove it

# unit: (points per unit, marks per unit, marks per half unit, snap in points)
UNITS = {
    "cm": (72.0 / 2.54, 4, 2, 72.0 / 25.4),
    "in": (72.0, 8, 4, 72.0 / 16),
}


def default_unit():
    """Inches where US paper is used, centimeters elsewhere"""
    return "in" if Gtk.PaperSize.get_default().startswith("na_") else "cm"


def _rect(x, y, width, height):
    return Graphene.Rect().init(x, y, width, height)


def _with_alpha(color, alpha):
    result = color.copy()
    result.alpha = color.alpha * alpha
    return result


def draw_tab_mark(snapshot, kind, x, bottom, color):
    """Draw the usual sign of a tab stop: an L, an upside down T or a mirrored L"""
    snapshot.append_color(color, _rect(x - 1, bottom - 8, 2, 8))
    left = {"left": x - 1, "center": x - 5, "right": x - 6}[kind]
    width = 10 if kind == "center" else 7
    snapshot.append_color(color, _rect(left, bottom - 2, width, 2))


class TabMark(Gtk.Widget):
    """The sign of the tab type that a click on the ruler adds"""
    __gtype_name__ = "WebkitWordTabMark"

    def __init__(self):
        super().__init__()
        self.kind = "left"
        self.set_size_request(16, 16)

    def do_snapshot(self, snapshot):
        draw_tab_mark(snapshot, self.kind, self.get_width() / 2,
                      self.get_height() / 2 + 4, self.get_color())


class Ruler(Gtk.Widget):
    """Horizontal ruler. All positions are kept in points on the page."""
    __gtype_name__ = "WebkitWordRuler"

    def __init__(self, app, win):
        super().__init__()
        self.app = app
        self.win = win
        self.unit = app.ruler_unit
        self.tab_type = "left"
        self.info = None        # what the page reported, see reportRuler() in tab_stops.py
        self.drag = None        # what is being dragged
        self.popover = None
        self.set_size_request(-1, HEIGHT)
        self.set_hexpand(True)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._on_tooltip)

        drag = Gtk.GestureDrag.new()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        drag.connect("cancel", lambda gesture, sequence: self._finish_drag())
        self.add_controller(drag)

        menu_click = Gtk.GestureClick.new()
        menu_click.set_button(Gdk.BUTTON_SECONDARY)
        menu_click.connect("pressed", self._on_menu_click)
        self.add_controller(menu_click)

        motion = Gtk.EventControllerMotion.new()
        motion.connect("motion", self._on_motion)
        self.add_controller(motion)

    # ------------------------------------------------------------- geometry

    def update(self, info):
        self.info = info
        self.queue_draw()

    @property
    def _px_per_pt(self):
        return self.info["scale"] * 96 / 72

    def _x(self, page_pt):
        """Page position in points -> widget x"""
        return self.info["left"] + page_pt * self._px_per_pt

    def _page_pt(self, x):
        return (x - self.info["left"]) / self._px_per_pt

    def _stop_to_page(self, pos):
        """Tab stops count from the edge where the text of their area starts"""
        info = self.info
        if info["rtl"]:
            return info["areaLeft"] + info["areaWidth"] - pos
        return info["areaLeft"] + pos

    def _page_to_stop(self, page_pt):
        info = self.info
        if info["rtl"]:
            return info["areaLeft"] + info["areaWidth"] - page_pt
        return page_pt - info["areaLeft"]

    def _snap(self, value):
        step = UNITS[self.unit][3]
        return round(value / step) * step

    def _snap_stop(self, x):
        """Tab stop position for the pointer; the edge of the text attracts it"""
        pos = self._page_to_stop(self._page_pt(x))
        width = self.info["areaWidth"]
        if abs(pos - width) * self._px_per_pt <= 5:
            return width
        return self._snap(pos)

    def _stop_at(self, x, y):
        """The tab stop under the pointer"""
        # On a page margin, the upper half of the ruler is for the margin
        if y < (BAND_TOP + BAND_BOTTOM) / 2 and self._margin_at(x):
            return None
        best = None
        if self.info and self.info["areaLeft"] is not None:
            for stop in self.info["stops"]:
                distance = abs(self._x(self._stop_to_page(stop["pos"])) - x)
                if distance <= 7 and (best is None or distance < best[0]):
                    best = (distance, stop)
        return best[1] if best else None

    def _margin_at(self, x):
        """The page margin whose edge is under the pointer"""
        if not self.info:
            return None
        m = page_layout.page_metrics(self.win.page_setup)
        if abs(self._x(m["left"]) - x) <= 4:
            return "left"
        if abs(self._x(m["width"] - m["right"]) - x) <= 4:
            return "right"
        return None

    def _new_stop_position(self, x):
        """Where a click at x puts a new tab stop, None outside the text area"""
        if not self.info or self.info["areaLeft"] is None:
            return None
        pos = self._snap_stop(x)
        return pos if 0 < pos <= self.info["areaWidth"] + 0.5 else None

    def _format(self, points):
        digits = 1 if self.unit == "cm" else 2
        return f"{points / UNITS[self.unit][0]:.{digits}f} {self.unit}"

    # -------------------------------------------------------------- drawing

    def do_snapshot(self, snapshot):
        if not self.info:
            return
        color = self.get_color()
        m = page_layout.page_metrics(self.win.page_setup)
        left, right = m["left"], m["width"] - m["right"]
        drag = self.drag
        if drag and drag["what"] == "margin":
            if drag["side"] == "left":
                left = drag["page"]
            else:
                right = drag["page"]

        # The paper, and on it the part between the margins
        height = BAND_BOTTOM - BAND_TOP
        snapshot.append_color(_with_alpha(color, 0.10),
                              _rect(self._x(0), BAND_TOP, self._x(m["width"]) - self._x(0), height))
        text_band = _rect(self._x(left), BAND_TOP, self._x(right) - self._x(left), height)
        dark = color.red + color.green + color.blue > 1.5
        paper = Gdk.RGBA()
        paper.parse("#3a3a3a" if dark else "#ffffff")
        snapshot.append_color(paper, text_band)
        for edge in (left, right):
            snapshot.append_color(_with_alpha(color, 0.45),
                                  _rect(round(self._x(edge)) - 0.5, BAND_TOP, 1, height))

        self._draw_scale(snapshot, color, left, m["width"])

        if self.info["areaLeft"] is None:
            return
        faded = _with_alpha(color, 0.35)
        for stop in self.info["stops"]:
            if drag and drag["what"] == "stop" and drag["from"] == stop["pos"]:
                continue
            self._draw_stop(snapshot, stop["type"], stop["pos"], color)
        if drag and drag["what"] == "stop" and drag["pos"] is not None:
            self._draw_stop(snapshot, drag["type"], drag["pos"],
                            faded if drag["removed"] else color)

    def _draw_stop(self, snapshot, kind, pos, color):
        if self.info["rtl"]:
            kind = {"left": "right", "right": "left"}.get(kind, kind)
        draw_tab_mark(snapshot, kind, self._x(self._stop_to_page(pos)), BAND_BOTTOM + 1, color)

    def _draw_scale(self, snapshot, color, origin, page_width):
        """Numbers and marks, counted from the left margin in both directions"""
        per_unit, marks, half, _ = UNITS[self.unit]
        step = per_unit / marks
        middle = (BAND_TOP + BAND_BOTTOM) / 2 - 1
        strong, weak = _with_alpha(color, 0.75), _with_alpha(color, 0.4)
        # Fewer marks and numbers when zoomed out
        fine = step * self._px_per_pt >= 4.5
        every = 1 if per_unit * self._px_per_pt >= 22 else 2
        layout = self.create_pango_layout("")
        font = self.get_pango_context().get_font_description().copy()
        font.set_absolute_size(10 * Pango.SCALE)
        layout.set_font_description(font)

        first = -int(origin / step)
        last = int((page_width - origin) / step)
        for i in range(first, last + 1):
            x = self._x(origin + i * step)
            if i == 0 or x < -20 or x > self.get_width() + 20:
                continue
            if i % marks == 0:
                number = abs(i) // marks
                if number % every:
                    continue
                layout.set_text(str(number), -1)
                width, height = layout.get_pixel_size()
                snapshot.save()
                snapshot.translate(Graphene.Point().init(round(x - width / 2), round(middle - height / 2)))
                snapshot.append_layout(layout, strong)
                snapshot.restore()
            elif i % half == 0:
                snapshot.append_color(weak, _rect(round(x), middle - 3, 1, 6))
            elif fine:
                snapshot.append_color(weak, _rect(round(x), middle - 1.5, 1, 3))

    # ---------------------------------------------------------- interaction

    def _on_motion(self, controller, x, y):
        if self.drag:
            return
        margin = not self._stop_at(x, y) and self._margin_at(x)
        self.set_cursor_from_name("col-resize" if margin else None)

    def _on_tooltip(self, widget, x, y, keyboard, tooltip):
        if self.drag:
            return False
        stop = self._stop_at(x, y)
        margin = self._margin_at(x)
        if stop:
            text = (f"{TAB_NAMES[stop['type']]} at {self._format(stop['pos'])}\n"
                    "Drag to move, drag off the ruler to remove")
        elif margin:
            m = page_layout.page_metrics(self.win.page_setup)
            text = f"{margin.capitalize()} margin: {self._format(m[margin])}\nDrag to change"
            if self._new_stop_position(x) is not None:
                text += f", click to add a {TAB_NAMES[self.tab_type].lower()}"
        elif self._new_stop_position(x) is not None:
            text = f"Click to add a {TAB_NAMES[self.tab_type].lower()}"
        else:
            return False
        tooltip.set_text(text)
        return True

    def _on_drag_begin(self, gesture, x, y):
        self.drag = None
        stop = self._stop_at(x, y)
        margin = self._margin_at(x)
        if stop:
            self.drag = {"what": "stop", "from": stop["pos"], "pos": stop["pos"],
                         "type": stop["type"], "removed": False}
        elif margin:
            m = page_layout.page_metrics(self.win.page_setup)
            page = m["left"] if margin == "left" else m["width"] - m["right"]
            self.drag = {"what": "margin", "side": margin, "from": page, "page": page,
                         "stop": self._new_stop_position(x)}
        else:
            pos = self._new_stop_position(x)
            if pos is None:
                gesture.set_state(Gtk.EventSequenceState.DENIED)
                return
            self.drag = {"what": "stop", "from": None, "pos": pos,
                         "type": self.tab_type, "removed": False}
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._show_drag()

    def _on_drag_update(self, gesture, dx, dy):
        drag = self.drag
        if not drag or not self.info:
            return
        _, x, y = gesture.get_start_point()
        # Do not move anything because of a shaky click
        if not drag.get("moving") and abs(dx) < 3 and abs(dy) < 3:
            return
        drag["moving"] = True
        x, y = x + dx, y + dy
        if drag["what"] == "stop":
            drag["removed"] = not -REMOVE_DISTANCE <= y <= HEIGHT + REMOVE_DISTANCE
            pos = self._snap_stop(x)
            step = UNITS[self.unit][3]
            drag["pos"] = min(max(pos, step), self.info["areaWidth"])
        else:
            m = page_layout.page_metrics(self.win.page_setup)
            room = page_layout.MIN_CONTENT_PT
            page = self._page_pt(x)
            if drag["side"] == "left":
                page = min(max(self._snap(page), 0), m["width"] - m["right"] - room)
            else:
                page = max(min(m["width"] - self._snap(m["width"] - page), m["width"]),
                           m["left"] + room)
            drag["page"] = page
        self._show_drag()

    def _show_drag(self):
        drag = self.drag
        if drag["what"] == "stop":
            page = self._stop_to_page(drag["pos"])
            text = ("Release to remove the tab stop" if drag["removed"]
                    else f"{TAB_NAMES[drag['type']]} at {self._format(drag['pos'])}")
            guide = None if drag["removed"] else self._x(page)
        else:
            page = drag["page"]
            width = page_layout.page_metrics(self.win.page_setup)["width"]
            margin = page if drag["side"] == "left" else width - page
            text = f"{drag['side'].capitalize()} margin: {self._format(margin)}"
            guide = self._x(page)
        self.win.statusbar.set_text(text)
        self.app.execute_js(self.win, f"showRulerGuide({json.dumps(guide)});")
        self.queue_draw()

    def _on_drag_end(self, gesture, dx, dy):
        drag = self.drag
        self._finish_drag()
        if not drag or not self.info:
            return
        if drag["what"] == "stop":
            to = None if drag["removed"] else drag["pos"]
            if drag["from"] != to:
                self._move_stop(drag["from"], to, drag["type"])
        elif not drag.get("moving"):
            # A click on the edge of the text puts a tab there, usually a right tab
            if drag["stop"] is not None:
                self._move_stop(None, drag["stop"], self.tab_type)
        elif drag["page"] != drag["from"]:
            self._set_margin(drag["side"], drag["page"])
        self.win.webview.grab_focus()

    def _finish_drag(self):
        if self.drag:
            self.drag = None
            self.app.execute_js(self.win, "showRulerGuide(null);")
            self.queue_draw()

    def _move_stop(self, old, new, kind):
        """Add (old is None), move or remove (new is None) a tab stop"""
        # Show it at once, the page confirms it a moment later
        stops = [s for s in self.info["stops"] if s["pos"] not in (old, new)]
        if new is not None:
            stops.append({"pos": new, "type": kind})
        self.info["stops"] = stops
        self.queue_draw()
        self.app.execute_js(
            self.win, f"moveTabStop({json.dumps(old)}, {json.dumps(new)}, {json.dumps(kind)});")
        self.win.statusbar.set_text(
            "Tab stop removed" if new is None else f"{TAB_NAMES[kind]} at {self._format(new)}")

    def _set_margin(self, side, page):
        m = page_layout.page_metrics(self.win.page_setup)
        m[side] = page if side == "left" else m["width"] - page
        old = self.win.page_setup
        setup = page_layout.make_page_setup(old.get_paper_size(), old.get_orientation(),
                                            m["top"], m["right"], m["bottom"], m["left"])
        self.app.set_window_page_setup(self.win, setup)
        self.win.modified = True    # it is saved with the document
        self.app.update_window_title(self.win)
        self.win.statusbar.set_text(f"{side.capitalize()} margin: {self._format(m[side])}")

    # ----------------------------------------------------------------- menu

    def _on_menu_click(self, gesture, n_press, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        stop = self._stop_at(x, y)
        pos = stop["pos"] if stop else self._new_stop_position(x)
        old = stop["pos"] if stop else None

        group = Gio.SimpleActionGroup()
        def add_action(name, callback):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *args: (callback(), self.win.webview.grab_focus()))
            group.add_action(action)

        menu = Gio.Menu()
        if pos is not None:
            section = Gio.Menu()
            for kind in TAB_TYPES:
                if stop and stop["type"] == kind:
                    continue
                add_action(kind, lambda kind=kind: self._move_stop(old, pos, kind))
                section.append(("Change to " if stop else "Add ") + TAB_NAMES[kind], f"ruler.{kind}")
            menu.append_section(None, section)
        section = Gio.Menu()
        if stop:
            add_action("remove", lambda: self._move_stop(old, None, stop["type"]))
            section.append("Remove Tab", "ruler.remove")
        if self.info and self.info["stops"]:
            add_action("clear", self._clear_stops)
            section.append("Remove All Tabs of Paragraph", "ruler.clear")
        menu.append_section(None, section)
        section = Gio.Menu()
        other = "in" if self.unit == "cm" else "cm"
        add_action("unit", lambda: self.app.set_ruler_unit(other))
        section.append("Use Inches" if other == "in" else "Use Centimeters", "ruler.unit")
        menu.append_section(None, section)

        self.insert_action_group("ruler", group)
        if self.popover:
            self.popover.unparent()
        self.popover = Gtk.PopoverMenu.new_from_model(menu)
        self.popover.set_parent(self)
        self.popover.set_has_arrow(False)
        self.popover.set_halign(Gtk.Align.START)
        area = Gdk.Rectangle()
        area.x, area.y, area.width, area.height = int(x), HEIGHT - 4, 1, 1
        self.popover.set_pointing_to(area)
        self.popover.popup()

    def _clear_stops(self):
        self.info["stops"] = []
        self.queue_draw()
        self.app.execute_js(self.win, "clearTabStops();")
        self.win.statusbar.set_text("Tab stops removed")

    def do_size_allocate(self, width, height, baseline):
        if self.popover:
            self.popover.present()

    def do_unroot(self):
        if self.popover:
            self.popover.unparent()
            self.popover = None
        Gtk.Widget.do_unroot(self)


# ------------------------------------------------------------ window methods

def create_ruler(self, win):
    """Create the ruler with the tab type button at its left end"""
    win.ruler = Ruler(self, win)

    mark = TabMark()
    button = Gtk.Button()
    button.set_child(mark)
    button.add_css_class("flat")
    button.add_css_class("ruler-tab-type")
    button.set_halign(Gtk.Align.START)
    button.set_valign(Gtk.Align.CENTER)
    button.set_focus_on_click(False)

    def show_type():
        button.set_tooltip_text(
            f"{TAB_NAMES[win.ruler.tab_type]}. Click the ruler to add it, click here to change the type")
        button.update_property([Gtk.AccessibleProperty.LABEL], [TAB_NAMES[win.ruler.tab_type]])
        mark.kind = win.ruler.tab_type
        mark.queue_draw()

    def next_type(btn):
        index = TAB_TYPES.index(win.ruler.tab_type)
        win.ruler.tab_type = TAB_TYPES[(index + 1) % len(TAB_TYPES)]
        show_type()
        win.statusbar.set_text(f"{TAB_NAMES[win.ruler.tab_type]}: click the ruler to add it")

    button.connect("clicked", next_type)
    show_type()
    win.ruler_tab_button = button

    # On top of the ruler, so that ruler and page share the same x coordinates
    win.ruler_box = Gtk.Overlay()
    win.ruler_box.set_child(win.ruler)
    win.ruler_box.add_overlay(button)
    self.update_ruler_visibility(win)
    return win.ruler_box


def update_ruler_visibility(self, win):
    """The ruler belongs to page layout; rich text has no page to measure"""
    win.ruler_box.set_visible(self.show_ruler and win.view_mode == page_layout.PAGE_VIEW)


def on_ruler_info(self, win, manager, result):
    """The page moved, or the cursor is in another paragraph"""
    try:
        win.ruler.update(json.loads(result.to_string()))
    except (ValueError, KeyError) as e:
        print(f"Error reading ruler info: {e}")


def on_show_ruler_changed(self, win, action, value):
    """Show or hide the ruler in all windows and remember it"""
    self.show_ruler = value.get_boolean()
    page_layout.save_view_settings(ruler=self.show_ruler)
    for window in self.windows:
        if hasattr(window, "ruler_box"):
            window.show_ruler_action.set_state(value)
            self.update_ruler_visibility(window)


def set_ruler_unit(self, unit):
    """Use centimeters or inches on all rulers and remember it"""
    self.ruler_unit = unit
    page_layout.save_view_settings(unit=unit)
    for window in self.windows:
        if hasattr(window, "ruler"):
            window.ruler.unit = unit
            window.ruler.queue_draw()
