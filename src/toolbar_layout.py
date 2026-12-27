#!/usr/bin/env python3
# toolbar_layout.py - the frequently used and the classic arrangement of the toolbars
#
# Every button exists once. Its group is registered under a name when it is created,
# and arrange_toolbars() puts the groups into the two toolbars.
from gi.repository import GLib
import page_layout

FREQUENT = "frequent"
CLASSIC = "classic"

# (upper toolbar, lower toolbar)
LAYOUTS = {
    FREQUENT: (
        ["file", "edit", "undo", "print", "color", "wordart", "insert"],
        ["style", "basic", "alignment", "list", "script", "marks", "spacing", "columns",
         "direction", "html"],
    ),
    CLASSIC: (
        ["file", "edit", "undo", "print", "html"],
        ["style", "basic", "script", "list", "marks", "spacing", "columns", "color",
         "alignment", "wordart", "insert", "direction"],
    ),
}

# Hidden in the frequently used layout until "Show All Toolbar Buttons" is on
RARE_GROUPS = ["html", "script", "marks", "spacing", "columns", "direction"]


def add_toolbar_group(win, name, group):
    """Register a group of toolbar buttons; arrange_toolbars() places it"""
    if not hasattr(win, "toolbar_groups"):
        win.toolbar_groups = {}
    win.toolbar_groups[name] = group


def arrange_toolbars(self, win):
    """Place the button groups for the current layout and show or hide the rare ones"""
    frequent = self.toolbar_layout == FREQUENT
    show_rare = not frequent or self.show_all_buttons
    groups = win.toolbar_groups
    for group in groups.values():
        if group.get_parent():
            group.get_parent().remove(group)

    upper, lower = LAYOUTS[self.toolbar_layout]
    for toolbar, names in ((win.file_toolbar, upper), (win.toolbars_wrapbox, lower)):
        for name in names:
            toolbar.append(groups[name])
            groups[name].set_visible(show_rare or name not in RARE_GROUPS)
    for button in win.rare_buttons:
        button.set_visible(show_rare)

    win.show_all_buttons_action.set_enabled(frequent)
    win.file_toolbar_toggle.set_visible(not frequent)


def show_file_toolbar(self, win, visible):
    """Show or hide the file toolbar, keeping its headerbar button in step"""
    win.file_toolbar_revealer.set_reveal_child(visible)
    toggle = win.file_toolbar_toggle
    toggle.handler_block(toggle.toggle_handler_id)
    toggle.set_active(visible)
    toggle.handler_unblock(toggle.toggle_handler_id)


def set_toolbar_layout(self, layout):
    """Use a toolbar layout in all windows and remember it"""
    self.toolbar_layout = layout
    for win in self.windows:
        self.arrange_toolbars(win)
        # The classic layout starts with the file toolbar hidden behind its button
        self.show_file_toolbar(win, layout == FREQUENT)
    page_layout.save_view_settings(toolbar_layout=layout)


def set_show_all_buttons(self, show):
    """Show or hide the rarely used buttons in all windows and remember it"""
    self.show_all_buttons = show
    for win in self.windows:
        win.show_all_buttons_action.set_state(GLib.Variant.new_boolean(show))
        self.arrange_toolbars(win)
    page_layout.save_view_settings(show_all_buttons=show)
