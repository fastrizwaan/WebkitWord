#!/usr/bin/env python3
# page_layout.py - paginated (word processor) view, page setup and page breaks
#
# The document always stays one contenteditable (#editor). In page view WebKit
# itself fragments it into fixed-height columns that are stacked vertically
# (-webkit-column-axis), one column per page, so text, lists and tables flow from
# page to page while editing. The paper is drawn behind it in #pages. Nothing is
# ever added to the document, so undo, find, saving and the rich text view all
# work on exactly the same content.
import json
import os
import re
from gi.repository import Gtk, GLib

PAGE_VIEW = "page"
RICH_TEXT_VIEW = "richtext"

PAPER_SIZES = [
    ("A4", Gtk.PAPER_NAME_A4),
    ("US Letter", Gtk.PAPER_NAME_LETTER),
    ("Legal", Gtk.PAPER_NAME_LEGAL),
    ("A3", Gtk.PAPER_NAME_A3),
    ("A5", Gtk.PAPER_NAME_A5),
]

MIN_CONTENT_PT = 72.0  # smallest usable text area left between the margins

_UNIT_TO_PT = {"pt": 1.0, "in": 72.0, "cm": 72.0 / 2.54, "mm": 72.0 / 25.4, "px": 0.75, "pc": 12.0}


# ---------------------------------------------------------------- page setup

def paper_size_choices(page_setup):
    """Return (labels, paper_sizes, selected_index) for a paper size dropdown.

    A document with a non-standard paper size gets an extra "Custom" entry.
    """
    labels = [label for label, _ in PAPER_SIZES]
    papers = [Gtk.PaperSize.new(name) for _, name in PAPER_SIZES]
    current = page_setup.get_paper_size()
    for i, paper in enumerate(papers):
        if _same_size(paper, current):
            return labels, papers, i
    width = current.get_width(Gtk.Unit.MM)
    height = current.get_height(Gtk.Unit.MM)
    labels.append(f"Custom ({width:.0f} × {height:.0f} mm)")
    papers.append(current.copy())
    return labels, papers, len(papers) - 1


def _same_size(a, b):
    points = Gtk.Unit.POINTS
    return (abs(a.get_width(points) - b.get_width(points)) < 2 and
            abs(a.get_height(points) - b.get_height(points)) < 2)


def make_page_setup(paper_size, orientation, top, right, bottom, left):
    """Build a Gtk.PageSetup, margins in points"""
    setup = Gtk.PageSetup.new()
    setup.set_paper_size(paper_size)
    setup.set_orientation(orientation)
    setup.set_top_margin(top, Gtk.Unit.POINTS)
    setup.set_right_margin(right, Gtk.Unit.POINTS)
    setup.set_bottom_margin(bottom, Gtk.Unit.POINTS)
    setup.set_left_margin(left, Gtk.Unit.POINTS)
    return setup


def page_metrics(page_setup):
    """Paper size (orientation applied) and margins, in points"""
    points = Gtk.Unit.POINTS
    return {
        "width": page_setup.get_paper_width(points),
        "height": page_setup.get_paper_height(points),
        "top": page_setup.get_top_margin(points),
        "right": page_setup.get_right_margin(points),
        "bottom": page_setup.get_bottom_margin(points),
        "left": page_setup.get_left_margin(points),
    }


def margins_fit(page_setup):
    """True if the margins leave a usable text area"""
    m = page_metrics(page_setup)
    return (m["width"] - m["left"] - m["right"] >= MIN_CONTENT_PT and
            m["height"] - m["top"] - m["bottom"] >= MIN_CONTENT_PT)


def page_setup_to_css(page_setup):
    """Describe the page setup as a CSS @page rule, so it travels with the document"""
    m = page_metrics(page_setup)
    return ("@page { size: %.2fpt %.2fpt; margin: %.2fpt %.2fpt %.2fpt %.2fpt; }" %
            (m["width"], m["height"], m["top"], m["right"], m["bottom"], m["left"]))


def page_setup_from_html(html, fallback):
    """Read the first @page rule of an HTML document (ours or LibreOffice's).

    Returns a Gtk.PageSetup, or None if the document does not define its page.
    """
    rule = re.search(r'@page\s*(?::\w+\s*)?\{([^}]*)\}', html)
    if not rule:
        return None

    def lengths(value):
        found = re.findall(r'(?<![\w.])(\d*\.?\d+)\s*(pt|in|cm|mm|px|pc)\b', value)
        return [float(number) * _UNIT_TO_PT[unit] for number, unit in found]

    m = page_metrics(fallback)
    declared = False
    for name, value in re.findall(r'([\w-]+)\s*:\s*([^;]+)', rule.group(1)):
        name = name.lower()
        # A bare 0 is a valid length
        values = lengths(re.sub(r'(?<![\w.])0(?![\w.])', '0pt', value))
        if not values:
            continue
        if name == "size" and len(values) == 2:
            m["width"], m["height"] = values
        elif name == "margin":
            top = values[0]
            right = values[1] if len(values) > 1 else top
            bottom = values[2] if len(values) > 2 else top
            left = values[3] if len(values) > 3 else right
            m.update(top=top, right=right, bottom=bottom, left=left)
        elif name in ("margin-top", "margin-right", "margin-bottom", "margin-left"):
            m[name[7:]] = values[0]
        else:
            continue
        declared = True
    if not declared or m["width"] <= 0 or m["height"] <= 0:
        return None

    landscape = m["width"] > m["height"]
    short, long = sorted((m["width"], m["height"]))
    paper = Gtk.PaperSize.new_custom("custom", "Custom", short, long, Gtk.Unit.POINTS)
    for _, name in PAPER_SIZES:
        if _same_size(Gtk.PaperSize.new(name), paper):
            paper = Gtk.PaperSize.new(name)
            break
    setup = make_page_setup(
        paper,
        Gtk.PageOrientation.LANDSCAPE if landscape else Gtk.PageOrientation.PORTRAIT,
        m["top"], m["right"], m["bottom"], m["left"])
    return setup if margins_fit(setup) else None


def portable_page_breaks(html):
    """Write page breaks as page-break-*, which word processors understand too"""
    return re.sub(r'(style="[^"]*?)(?<![\w-])break-(before|after):\s*page\b',
                  r'\1page-break-\2: always', html)


def page_setup_js_call(page_setup):
    """JavaScript that applies a page setup to the editor"""
    return (f"setPageSetup({json.dumps(page_metrics(page_setup))}, "
            f"{json.dumps(page_setup_to_css(page_setup))});")


def set_window_page_setup(self, win, page_setup):
    """Use a page setup for this window's document and lay it out again"""
    win.page_setup = page_setup
    self.execute_js(win, page_setup_js_call(page_setup) + " recordPageSetup();")


def on_page_setup_restored(self, win, manager, result):
    """Undo or redo brought another page setup back"""
    setup = page_setup_from_html(result.to_string(), win.page_setup)
    if setup:
        win.page_setup = setup


# ------------------------------------------------------------------ view mode

def _view_settings_path():
    return os.path.join(GLib.get_user_config_dir(), "webkitword", "view.json")


def load_view_settings():
    """Return the view settings used last time: view_mode, ruler and unit"""
    try:
        with open(_view_settings_path(), encoding="utf-8") as f:
            settings = json.load(f)
            if isinstance(settings, dict):
                return settings
    except (OSError, ValueError):
        pass
    return {}


def load_view_mode():
    """Return the view mode used last time, page layout by default"""
    is_rich_text = load_view_settings().get("view_mode") == RICH_TEXT_VIEW
    return RICH_TEXT_VIEW if is_rich_text else PAGE_VIEW


def save_view_settings(**changes):
    try:
        path = _view_settings_path()
        settings = {**load_view_settings(), **changes}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settings, f)
    except OSError as e:
        print(f"Could not remember view settings: {e}")


def set_view_mode(self, win, mode):
    """Switch a window between page layout and rich text editing"""
    if mode not in (PAGE_VIEW, RICH_TEXT_VIEW):
        return
    win.view_mode = mode
    win.view_mode_action.set_state(GLib.Variant.new_string(mode))
    is_page = mode == PAGE_VIEW
    if win.page_view_button.get_active() != is_page:
        win.page_view_button.set_active(is_page)
    win.page_label.set_visible(is_page)
    win.fit_width_action.set_enabled(is_page)
    self.update_ruler_visibility(win)
    self.execute_js(win, f"setPageView({json.dumps(is_page)});")
    win.statusbar.set_text("Page layout" if is_page else "Rich text")

    # New windows open in the mode chosen last
    self.default_view_mode = mode
    save_view_settings(view_mode=mode)
    win.webview.grab_focus()


def send_view_options(self, win):
    """Tell the page whether to fit the window width and whether the window is large"""
    wide = self.side_by_side and (win.is_maximized() or win.is_fullscreen())
    fit = win.fit_width_action.get_state().get_boolean()
    self.execute_js(win, f"setViewOptions({json.dumps(fit)}, {json.dumps(wide)});")


def set_fit_width(self, win, fit):
    """Keep the pages as wide as the window, or return to the size used before"""
    win.fit_width_action.set_state(GLib.Variant.new_boolean(fit))
    self.send_view_options(win)
    self.fit_width = fit        # for new windows
    save_view_settings(fit_width=fit)
    win.statusbar.set_text("Fit to window width" if fit else "Zoom as before")
    win.webview.grab_focus()


def set_side_by_side(self, enabled):
    """Show pages side by side in maximized windows, or always below each other"""
    self.side_by_side = enabled
    for win in self.windows:
        win.side_by_side_action.set_state(GLib.Variant.new_boolean(enabled))
        self.send_view_options(win)
    save_view_settings(side_by_side=enabled)


def on_zoom_info(self, win, manager, result):
    """Show a zoom that the page worked out from the width of the window"""
    try:
        info = json.loads(result.to_string())
        zoom = info["zoom"]
        win.zoom_from_page = True
        win.zoom_scale.set_value(zoom)
        win.zoom_from_page = False
        win.zoom_level = zoom
        win.zoom_label.set_text(f"{zoom}%")
    except (ValueError, KeyError) as e:
        print(f"Error reading zoom: {e}")


def end_fit_width(self, win):
    """The user picked a zoom level"""
    if win.fit_width_action.get_state().get_boolean():
        win.fit_width_action.set_state(GLib.Variant.new_boolean(False))
        self.fit_width = False
        save_view_settings(fit_width=False)


def on_page_info(self, win, manager, result):
    """Show the page the cursor is on"""
    try:
        info = json.loads(result.to_string())
        win.page_label.set_text(f"Page {info['page']} of {info['pages']}")
    except (ValueError, KeyError) as e:
        print(f"Error reading page info: {e}")


def on_insert_page_break(self, win, *args):
    """Start a new page at the cursor (Ctrl+Enter)"""
    self.execute_js(win, "insertPageBreak();")
    win.statusbar.set_text("Page break inserted")
    win.webview.grab_focus()
    return True


# ---------------------------------------------------------------- editor page

def page_layout_styles(self):
    """CSS for page view, rich text view and printing"""
    return """
        #pages { display: none; }
        #sheet { display: contents; }   /* rich text view: as if it were not there */

        /* Page breaks. The document stores standard CSS (page-break-before), which
           printing and other programs understand; columns need their own value. */
        #editor [style*="page-break-before: always"],
        #editor [style*="page-break-before:always"],
        #editor [style*="break-before: page"],
        #editor [style*="break-before:page"] {
            break-before: column !important;
        }
        #editor [style*="page-break-after: always"],
        #editor [style*="page-break-after:always"],
        #editor [style*="break-after: page"],
        #editor [style*="break-after:page"] {
            break-after: column !important;
        }

        /* The size condition matters: WebKit never finishes laying out stacked
           columns in a 0x0 view, which is what a window has until it is shown */
        @media screen and (min-width: 1px) and (min-height: 1px) {
            html.page-view, html.page-view body {
                height: auto !important;
                min-height: 100%;
                background-color: #dcdcdc;
            }
            html.page-view body {
                margin: 0;
                padding: 24px;
                box-sizing: border-box;
                min-width: min-content;
            }
            html.page-view #sheet {
                display: block;
                position: relative;
                width: var(--page-width);
                margin: 0 auto;
                cursor: text;
            }
            html.page-view #pages {
                display: block;
                position: absolute;
                inset: 0;
                pointer-events: none;
            }
            html.page-view .page {
                position: absolute;
                left: 0;
                width: 100%;
                height: var(--page-height);
                box-sizing: border-box;
                background-color: #ffffff;
                box-shadow: 0 2px 20px rgba(0,0,0,0.32);
            }
            html.page-view #editor {
                box-sizing: content-box;
                width: var(--content-width);
                height: var(--content-height);
                min-height: 0;
                padding: var(--margin-top) var(--margin-right) 0 var(--margin-left);
                overflow-wrap: break-word;
                -webkit-column-axis: vertical;
                column-count: 1;
                column-fill: auto;
                column-gap: var(--column-gap);
                column-rule: none;
            }
            /* Side by side: the pages form one row instead of a stack */
            html.side-by-side #sheet { width: var(--row-width); }
            html.side-by-side .page { width: var(--page-width); }
            html.side-by-side #editor {
                -webkit-column-axis: horizontal;
                column-gap: var(--row-column-gap);
                /* WebKit counts the height of all pages, which would leave empty
                   space to scroll through below the row */
                padding-bottom: var(--margin-bottom);
                overflow-y: clip;
            }
            html.relayout #editor { display: flow-root; }
            html.side-by-side #editor[dir="rtl"] {
                -webkit-column-progression: reverse;    /* also from left to right */
            }
            /* Pages are stacked, but columns inside the text run side by side */
            html.page-view #editor * { -webkit-column-axis: horizontal; }
            html.page-view #editor img {
                max-width: 100%;
                max-height: var(--content-height);
                object-fit: contain;
            }
            /* Rich text view has no pages, so mark where a page break is */
            html:not(.page-view) #editor [style*="page-break-before: always"],
            html:not(.page-view) #editor [style*="break-before: page"] {
                border-top: 1px dashed #999;
            }
        }
        @media screen and (prefers-color-scheme: dark) {
            html.page-view, html.page-view body { background-color: #141414; }
            html.page-view .page {
                background-color: #1e1e1e;
                box-shadow: 0 2px 20px rgba(0,0,0,0.9);
            }
        }

        #editor { orphans: 2; widows: 2; }
        #editor tr, #editor img { break-inside: avoid; }
        /* WebKit cuts through the lines of a column block that crosses pages */
        #editor [style*="column-count"] { break-inside: avoid; }
        #editor h1, #editor h2, #editor h3,
        #editor h4, #editor h5, #editor h6 { break-after: avoid; }

        /* On paper the printer's page setup provides the size and the margins */
        @media print {
            html, body {
                height: auto !important;
                margin: 0 !important;
                padding: 0 !important;
                background: #ffffff !important;
                color: #000000 !important;
            }
            #sheet, #editor { transform: none !important; }
            #sheet { margin: 0 !important; }
            #editor {
                /* The real width in pixels: WebKit then scales the document to exactly
                   fit the paper, so lines and pages break as they do on screen */
                width: var(--content-width);
                height: auto !important;
                min-height: 0;
                overflow-wrap: break-word;
                overflow-x: clip;       /* anything wider would shrink every page */
            }
            /* Not the dark theme's colors */
            #editor table th { background-color: #f0f0f0; }
            #editor table th[style*="rgb(42, 42, 42)"] { background-color: #f0f0f0 !important; }
            #editor table.text-box-table, #editor table.floating-table {
                background-color: #ffffff;
                box-shadow: none;
            }
            #editor img { max-width: 100%; max-height: var(--content-height); object-fit: contain; }
            .table-handle, .table-drag-handle { display: none !important; }
            #editor [style*="page-break-before: always"],
            #editor [style*="page-break-before:always"],
            #editor [style*="break-before: page"],
            #editor [style*="break-before:page"] { break-before: page !important; }
            #editor [style*="page-break-after: always"],
            #editor [style*="page-break-after:always"],
            #editor [style*="break-after: page"],
            #editor [style*="break-after:page"] { break-after: page !important; }
        }
    """


def page_layout_js(self):
    """JavaScript for pagination, view switching and page breaks"""
    setup = self.default_page_setup
    start_in_page_view = json.dumps(self.default_view_mode == PAGE_VIEW)
    return """
    const PAGE_GAP = 20;            // px between two sheets of paper
    const PAGE_PADDING = 24;        // px around the pages
    const pageLayout = {
        on: false, pages: 0, page: 0, pending: false,
        zoom: 1,            // the size shown now
        userZoom: 1,        // the size chosen by the user
        fit: false,         // fit the width of the window
        wide: false,        // the window is maximized: show pages side by side
        shrink: false,      // make two pages fit, until the user picks a size
        side: false         // pages are side by side now
    };

    // metrics: paper size and margins in points
    function setPageSetup(metrics, pageRule) {
        const px = value => value * 96 / 72;
        const p = pageLayout;
        p.width = px(metrics.width);
        p.height = px(metrics.height);
        p.marginTop = px(metrics.top);
        p.marginLeft = px(metrics.left);
        p.contentWidth = px(metrics.width - metrics.left - metrics.right);
        p.contentHeight = px(metrics.height - metrics.top - metrics.bottom);
        p.step = p.height + PAGE_GAP;   // from the top of one page to the next
        p.stepX = p.width + PAGE_GAP;   // the same for pages side by side

        const style = document.documentElement.style;
        style.setProperty('--page-width', px(metrics.width) + 'px');
        style.setProperty('--page-height', p.height + 'px');
        style.setProperty('--margin-top', p.marginTop + 'px');
        style.setProperty('--margin-bottom', px(metrics.bottom) + 'px');
        style.setProperty('--margin-right', px(metrics.right) + 'px');
        style.setProperty('--margin-left', p.marginLeft + 'px');
        style.setProperty('--content-width', p.contentWidth + 'px');
        style.setProperty('--content-height', p.contentHeight + 'px');
        style.setProperty('--column-gap', (p.step - p.contentHeight) + 'px');
        style.setProperty('--row-column-gap', (p.stepX - p.contentWidth) + 'px');

        // Kept in <head> so that saved documents remember their page setup
        let rule = document.getElementById('page-rule');
        if (!rule) {
            rule = document.createElement('style');
            rule.id = 'page-rule';
            document.head.appendChild(rule);
        }
        rule.textContent = pageRule;
        p.setup = { metrics: metrics, rule: pageRule };
        // Not a step of its own, unless recordPageSetup() makes it one
        const stack = window.undoStack || [];
        if (stack.length) p.replaced = stack[stack.length - 1].page;
        if (stack.length) stack[stack.length - 1].page = p.setup;
        p.pages = 0;                    // redraw the paper
        updateZoom();
        layoutAllTabs();
        schedulePagination();
    }

    // Make the page setup that was just applied an undo step
    function recordPageSetup() {
        const p = pageLayout;
        const stack = window.undoStack;
        if (!stack.length || !p.replaced || p.replaced.rule === p.setup.rule) return;
        stack[stack.length - 1].page = p.replaced;
        saveState();
        window.redoStack = [];
        window.webkit.messageHandlers.contentChanged.postMessage('changed');
    }

    function restorePageSetup(setup) {
        setPageSetup(setup.metrics, setup.rule);
        window.webkit.messageHandlers.pageSetup.postMessage(setup.rule);
    }

    // Where a page is on the sheet, before zooming
    function pageOrigin(index) {
        const p = pageLayout;
        return p.side ? { x: index * p.stepX, y: 0 } : { x: 0, y: index * p.step };
    }

    // Index of the page at a position in the window
    function pageAt(x, y) {
        const p = pageLayout;
        const box = document.getElementById('sheet').getBoundingClientRect();
        const index = p.side ? (x - box.left) / p.zoom / p.stepX
                             : (y - box.top) / p.zoom / p.step;
        return Math.min(Math.max(p.pages, 1) - 1, Math.max(0, Math.floor(index)));
    }

    function setPageView(on) {
        keepInSight(function() {
            pageLayout.on = on;
            document.documentElement.classList.toggle('page-view', on);
            updateZoom();
            layoutAllTabs();
            paginate();
        });
    }

    // Keep the cursor, or else the page in the middle of the window, where it is
    // while the layout changes
    function keepInSight(change) {
        const p = pageLayout;
        const visible = rect => rect && rect.top >= 0 && rect.top <= window.innerHeight &&
                                rect.left >= 0 && rect.left <= window.innerWidth;
        const caret = caretRect();
        const middle = window.innerHeight / 2;
        const box = document.getElementById('sheet').getBoundingClientRect();
        const page = pageAt(window.innerWidth / 2, middle);
        const within = p.on ? (middle - box.top) / p.zoom - pageOrigin(page).y : 0;
        const y = window.scrollY;
        // WebKit keeps the old size of the document if it is scrolled far
        if (p.side) window.scrollTo(0, 0);
        change();
        if (!p.side) window.scrollTo(0, y);
        const after = caretRect();
        if (visible(caret) && after) {
            window.scrollBy(0, after.top - caret.top);
            if (p.side) showPages(pageAt(after.left, after.top), window.scrollY, 'auto');
        } else if (p.on && p.pages && !visible(caret)) {
            const top = document.getElementById('sheet').getBoundingClientRect().top;
            const goal = window.scrollY + top + (pageOrigin(page).y + within) * p.zoom - middle;
            if (p.side) showPages(page, goal, 'auto'); else window.scrollTo(0, goal);
        }
    }

    // ---- zoom

    // A size chosen by the user; ends fitting to the window
    function setEditorZoom(factor) {
        const p = pageLayout;
        p.userZoom = factor;
        p.fit = p.shrink = false;
        p.reportedZoom = zoomReport(factor);    // the zoom slider shows it already
        updateZoom();
        if (!p.on) layoutAllTabs();     // the lines have another width now
    }

    // Whether to fit the width of the window, and whether the window has room for
    // pages side by side
    function setViewOptions(fit, wide) {
        const p = pageLayout;
        p.fit = fit;
        if (wide !== p.wide) p.shrink = wide;
        p.wide = wide;
        updateZoom();
    }

    function rowWidth(pages) {
        return pages * pageLayout.stepX - PAGE_GAP;
    }

    // Work out the size of the pages and whether they are side by side
    function updateZoom() {
        const p = pageLayout;
        const room = document.documentElement.clientWidth - 2 * PAGE_PADDING;
        let zoom = p.export ? 1 : p.userZoom;
        let side = false;
        if (p.on && !p.export && room > 0) {
            const pairZoom = room / rowWidth(2);
            side = p.wide && (p.pages || p.lastPages) > 1 && pairZoom >= 0.5;
            if (p.fit) zoom = Math.min(4, Math.max(0.5, side ? pairZoom : room / p.width));
            else if (side && p.shrink) zoom = Math.min(zoom, pairZoom);
            side = side && zoom <= pairZoom + 0.001;
        }
        if (!document.getElementById('sheet')) {
            p.zoom = zoom;
        } else if (side !== p.side) {
            keepInSight(function() {
                p.zoom = zoom;
                p.side = side;
                const root = document.documentElement;
                root.classList.toggle('side-by-side', side);
                // WebKit may keep the size of the old arrangement for scrolling;
                // laying out the editor from scratch corrects it
                root.classList.add('relayout');
                root.getBoundingClientRect();
                root.classList.remove('relayout');
                applyEditorZoom();
                p.pages = 0;
                paginate();
            });
        } else if (zoom !== p.zoom && p.on && !p.export) {
            keepInSight(function() {
                p.zoom = zoom;
                applyEditorZoom();
            });
        } else {
            p.zoom = zoom;
            applyEditorZoom();
        }
        reportZoom();
    }

    function zoomReport(zoom) {
        return JSON.stringify({ zoom: Math.round(zoom * 100), fit: pageLayout.fit });
    }

    // Tell the zoom slider about a size that did not come from it
    function reportZoom() {
        const p = pageLayout;
        const report = zoomReport(p.zoom);
        if (p.export || report === p.reportedZoom || !window.innerWidth) return;
        p.reportedZoom = report;
        try {
            window.webkit.messageHandlers.zoomInfo.postMessage(report);
        } catch (e) {
            console.log('Could not report the zoom:', e);
        }
    }

    function applyEditorZoom() {
        const factor = pageLayout.zoom === 1 ? '' : String(pageLayout.zoom);
        const editor = document.getElementById('editor');
        const sheet = document.getElementById('sheet');
        if (!editor || !sheet) return;
        // CSS zoom measures the text again at each size (and never draws it smaller
        // than 9px), so lines and tabs would move. Scaling keeps every line and page
        // break where it is.
        sheet.style.transform = pageLayout.on && factor ? 'scale(' + factor + ')' : '';
        fitScaledSheet();
        // Without pages the text gets as wide as fits into the window at this size
        const scaled = !pageLayout.on && factor;
        const full = scaled ? 'calc(100%% / ' + factor + ')' : '';
        editor.style.transform = scaled ? 'scale(' + factor + ')' : '';
        editor.style.transformOrigin = scaled ? 'top left' : '';
        editor.style.width = full;
        editor.style.height = full;
        reportRuler();
    }

    // A transform does not change the room an element takes, margins do that
    function fitScaledSheet() {
        const p = pageLayout;
        const pages = Math.max(1, p.pages);
        const width = p.side ? rowWidth(pages) : p.width;
        const height = p.side ? p.height : pages * p.step - PAGE_GAP;
        document.documentElement.style.setProperty('--row-width', width + 'px');
        const style = document.getElementById('sheet').style;
        if (!style.transform && !p.side) {
            style.transformOrigin = style.margin = '';
            return;
        }
        const extra = p.zoom - 1;
        style.transformOrigin = 'top left';
        let left = 'max(0px, (100%% - ' + width * p.zoom + 'px) / 2)', space = 0;
        if (p.side && pages > pagesInView()) {
            // Room to bring the first and the last group of pages to the middle
            const count = pagesInView();
            const room = document.documentElement.clientWidth - 2 * PAGE_PADDING;
            left = Math.max(0, (room - rowWidth(count) * p.zoom) / 2);
            space = left + (Math.ceil(pages / count) * count - pages) * p.stepX * p.zoom;
            left += 'px';
        }
        style.marginLeft = left;
        style.marginRight = (width * extra + space) + 'px';
        style.marginBottom = (extra * height) + 'px';
    }

    // ---- moving through pages that are side by side

    function pagesInView() {
        const p = pageLayout;
        const room = document.documentElement.clientWidth - 2 * PAGE_PADDING;
        return Math.max(1, Math.floor((room / p.zoom + PAGE_GAP + 1) / p.stepX));
    }

    // Bring the group of pages that contains a page to the middle of the window
    function showPages(page, top, behavior) {
        const p = pageLayout;
        const count = pagesInView();
        const first = Math.floor(page / count) * count;
        const left = window.scrollX + document.getElementById('sheet').getBoundingClientRect().left;
        const middle = left + (first * p.stepX + rowWidth(count) / 2) * p.zoom;
        window.scrollTo({ left: middle - document.documentElement.clientWidth / 2,
                          top: top, behavior: behavior });
    }

    // Show the cursor's pages when it moves to a page that is partly out of sight
    function followCursor(page) {
        const p = pageLayout;
        if (!p.side || p.mouseDown) return;
        const left = document.getElementById('sheet').getBoundingClientRect().left
                     + page * p.stepX * p.zoom;
        if (left < -1 || left + p.width * p.zoom > document.documentElement.clientWidth + 1) {
            showPages(page, window.scrollY, 'auto');
        }
    }

    function turnPages(direction) {
        const p = pageLayout;
        const count = pagesInView();
        const box = document.getElementById('sheet').getBoundingClientRect();
        // The group shown now is the one nearest to the middle of the window
        const middle = document.documentElement.clientWidth / 2 - box.left;
        const now = Math.round((middle / p.zoom - rowWidth(count) / 2) / p.stepX / count);
        const last = Math.floor((p.pages - 1) / count);
        const next = Math.min(last, Math.max(0, now + direction));
        if (next === now) return false;
        showPages(next * count, direction > 0 ? 0 : document.documentElement.scrollHeight, 'smooth');
        return true;
    }

    // Page Up and Page Down: the same place on the previous or next page
    function movePage(direction, extend) {
        const p = pageLayout;
        const editor = document.getElementById('editor');
        const rect = caretRect();
        if (!rect) return;
        const sheet = document.getElementById('sheet').getBoundingClientRect();
        const page = pageAt(rect.left, rect.top);
        const target = Math.min(p.pages - 1, Math.max(0, page + direction));
        // Stay inside the text, where there is always a line to find
        const x = Math.max(p.marginLeft + 2, (rect.left - sheet.left) / p.zoom - page * p.stepX);
        const y = (rect.top + rect.height / 2 - sheet.top) / p.zoom;
        showPages(target, window.scrollY, 'auto');
        const box = document.getElementById('sheet').getBoundingClientRect();
        const left = box.left + (target * p.stepX + x) * p.zoom;
        const low = Math.max(1, box.top + (p.marginTop + 2) * p.zoom);
        for (let top = Math.min(window.innerHeight - 2, box.top + y * p.zoom); ; top -= 6 * p.zoom) {
            top = Math.max(low, top);
            const element = document.elementFromPoint(left, top);
            const range = element && element !== editor && editor.contains(element)
                ? document.caretRangeFromPoint(left, top) : null;
            if (range && editor.contains(range.startContainer)) {
                const selection = window.getSelection();
                if (extend) selection.extend(range.startContainer, range.startOffset);
                else selection.collapse(range.startContainer, range.startOffset);
                return;
            }
            if (top === low) return;
        }
    }

    // The wheel scrolls down the pages in view, then on to the next ones
    function setupPageTurning() {
        let turned = 0, distance = 0, last = 0;
        window.addEventListener('wheel', function(e) {
            if (!pageLayout.side || e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
            const now = performance.now();
            if (now - turned < 450) {       // the rest of the same movement
                e.preventDefault();
                return;
            }
            const down = e.deltaY > 0;
            const end = document.documentElement.scrollHeight - window.innerHeight;
            if (down ? window.scrollY < end - 1 : window.scrollY > 1) {
                distance = 0;
                return;
            }
            e.preventDefault();
            if (now - last > 300 || distance * e.deltaY < 0) distance = 0;
            last = now;
            distance += e.deltaY * (e.deltaMode ? 40 : 1);
            if (Math.abs(distance) < 40) return;
            distance = 0;
            if (turnPages(down ? 1 : -1)) turned = now;
        }, { passive: false });
        document.addEventListener('keydown', function(e) {
            if (!pageLayout.side || e.ctrlKey || e.altKey || !/^Page(Up|Down)$/.test(e.key)) return;
            e.preventDefault();
            movePage(e.key === 'PageDown' ? 1 : -1, e.shiftKey);
        });
    }

    function schedulePagination() {
        if (pageLayout.pending) return;
        pageLayout.pending = true;
        const run = function() {
            if (!pageLayout.pending) return;
            pageLayout.pending = false;
            paginate();
        };
        requestAnimationFrame(run);
        setTimeout(run, 100);       // no frames are drawn while the window is hidden
    }

    function countStackedPages(editor) {
        const p = pageLayout;
        const beyondFirst = editor.scrollHeight - p.marginTop - p.contentHeight
                            - (p.step - p.contentHeight);
        return 1 + Math.max(0, Math.ceil((beyondFirst - 1) / p.step));
    }

    // The width does not tell: a wide table may stick out of the last page
    function countPagesInRow(editor) {
        const p = pageLayout;
        const left = editor.getBoundingClientRect().left;
        for (let node = editor.lastChild; node; node = node.previousSibling) {
            let rects = [];
            if (node.nodeType === 1) {
                if (getComputedStyle(node).position !== 'absolute') rects = node.getClientRects();
            } else if (node.nodeType === 3 && node.data.trim()) {
                const range = document.createRange();
                range.selectNodeContents(node);
                rects = range.getClientRects();
            }
            if (!rects.length) continue;
            const x = Math.max(...Array.from(rects, rect => rect.left));
            return 1 + Math.max(0, Math.floor((x - left) / p.zoom / p.stepX));
        }
        return 1;
    }

    // WebKit breaks the text into pages; count them and draw the paper behind
    function paginate() {
        const p = pageLayout;
        const editor = document.getElementById('editor');
        const sheet = document.getElementById('sheet');
        if (!p.on || !editor) {
            if (sheet) sheet.style.height = '';
            updatePrintPositions();
            return;
        }
        if (!window.innerWidth || !window.innerHeight) return;  // until 'resize'
        const pages = p.side ? countPagesInRow(editor) : countStackedPages(editor);
        if (pages !== p.pages) {
            const before = p.lastPages;
            p.pages = p.lastPages = pages;
            if ((before > 1) !== (pages > 1)) {     // from or to a single page
                updateZoom();
                if (p.pages !== pages) return;
            }
            const layer = document.getElementById('pages');
            while (layer.children.length > pages) layer.lastChild.remove();
            while (layer.children.length < pages) {
                const page = document.createElement('div');
                page.className = 'page';
                layer.appendChild(page);
            }
            Array.from(layer.children).forEach(function(page, i) {
                const origin = pageOrigin(i);
                page.style.left = origin.x + 'px';
                page.style.top = origin.y + 'px';
            });
            sheet.style.height = (pageOrigin(pages - 1).y + p.height) + 'px';
            fitScaledSheet();
            p.page = 0;
        }
        updatePrintPositions();
        reportPage();
        reportRuler();
    }

    const floatingPages = new WeakMap();    // floating table -> its page

    // Floating tables are positioned on the sheets of paper. When printing there are
    // no margins and gaps in between, so give them their place on paper with rules
    // in <head>; the document itself is not touched.
    function updatePrintPositions() {
        const p = pageLayout;
        const editor = document.getElementById('editor');
        let css = '', screenCss = '';
        if (p.on && editor) editor.querySelectorAll('.floating-table').forEach(function(table) {
            if (table.offsetParent !== editor) return;
            const top = parseFloat(table.style.top) || 0;
            const left = parseFloat(table.style.left) || 0;
            let page = Math.max(0, Math.floor(top / p.step));
            // It stays with its page while it is dragged
            if (typeof isDragging !== 'undefined' && isDragging && table === activeTable
                && floatingPages.has(table)) page = floatingPages.get(table);
            floatingPages.set(table, page);
            const y = Math.max(0, top - page * p.step - p.marginTop) + page * p.contentHeight;
            let selector = '';
            for (let node = table; node !== editor; node = node.parentNode) {
                const index = Array.prototype.indexOf.call(node.parentNode.children, node) + 1;
                selector = ' > :nth-child(' + index + ')' + selector;
            }
            css += '#editor' + selector + ' { top: ' + y + 'px !important; left: '
                 + Math.max(0, left - p.marginLeft) + 'px !important; }';
            // Positions are kept as if the pages were stacked
            if (p.side && page) screenCss += '#editor' + selector + ' { translate: '
                 + page * p.stepX + 'px ' + -page * p.step + 'px; }';
        });
        updateHeadStyle('screen-positions', 'screen', screenCss);
        updateHeadStyle('print-positions', 'print', css);
    }

    // After dragging a table to another page of the row, give it the position it
    // would have there if the pages were stacked
    function placeDraggedTable(table) {
        const p = pageLayout;
        if (!p.side || !table || !table.classList.contains('floating-table')) return;
        const box = table.getBoundingClientRect();
        const sheet = document.getElementById('sheet').getBoundingClientRect();
        const page = pageAt((box.left + box.right) / 2, box.top);
        const left = (box.left - sheet.left) / p.zoom - page * p.stepX;
        const top = Math.min(p.height - 1, Math.max(0, (box.top - sheet.top) / p.zoom));
        table.style.left = Math.round(left) + 'px';
        table.style.top = Math.round(top + page * p.step) + 'px';
        updatePrintPositions();
    }

    // Position for a new floating table: the middle of the window
    function floatingPosition(width, height) {
        const p = pageLayout;
        const box = document.getElementById('sheet').getBoundingClientRect();
        const page = p.side ? pageAt(window.innerWidth / 2 - 1, 0) : 0;
        return { left: (p.width - width / p.zoom) / 2,
                 top: (window.innerHeight / 2 - box.top - height / 2) / p.zoom + page * p.step };
    }

    function updateHeadStyle(id, media, css) {
        let style = document.getElementById(id);
        if (!style) {
            style = document.createElement('style');
            style.id = id;
            style.media = media;
            document.head.appendChild(style);
        }
        if (style.textContent !== css) style.textContent = css;
    }

    function caretRect() {
        const selection = window.getSelection();
        if (!selection.focusNode) return null;
        const range = document.createRange();
        range.setStart(selection.focusNode, selection.focusOffset);
        const rects = range.getClientRects();
        if (rects.length) return rects[rects.length - 1];
        // An empty line has no text to measure, use its element
        let node = selection.focusNode;
        if (node.nodeType === 1 && node.childNodes[selection.focusOffset]) {
            node = node.childNodes[selection.focusOffset];
        }
        if (node.nodeType !== 1) node = node.parentNode;
        return node.getClientRects()[0] || null;
    }

    function reportPage() {
        const p = pageLayout;
        const editor = document.getElementById('editor');
        if (!p.on || !p.pages) return;
        let page = p.page || 1;
        const rect = editor.contains(window.getSelection().focusNode) ? caretRect() : null;
        if (rect) page = pageAt(rect.left, rect.top) + 1;
        page = Math.min(Math.max(page, 1), p.pages);
        if (rect && page !== p.page) followCursor(page - 1);
        if (page === p.page) return;
        p.page = page;
        try {
            window.webkit.messageHandlers.pageInfo.postMessage(
                JSON.stringify({ page: page, pages: p.pages }));
        } catch (e) {
            console.log('Could not report the page:', e);
        }
    }

    // Clicks on the margins or below the text belong to the nearest line
    function setupSheetClicks(editor, sheet) {
        sheet.addEventListener('mousedown', function(e) {
            if (!pageLayout.on || e.button !== 0 || editor.contains(e.target)
                && e.target !== editor) return;
            const p = pageLayout;
            const box = sheet.getBoundingClientRect();
            const origin = pageOrigin(pageAt(e.clientX, e.clientY));
            const left = box.left + (origin.x + p.marginLeft) * p.zoom;
            const top = box.top + (origin.y + p.marginTop) * p.zoom;
            const x = Math.min(Math.max(e.clientX, left + 1), left + p.contentWidth * p.zoom - 1);
            const y = Math.min(Math.max(e.clientY, top + 2), top + p.contentHeight * p.zoom - 2);
            let range = null;
            for (let probe = y; probe > top && probe > 0; probe -= 6 * p.zoom) {
                const element = document.elementFromPoint(x, probe);
                if (!element || element === editor || !editor.contains(element)) continue;
                range = document.caretRangeFromPoint(x, probe);
                break;
            }
            if (!range || !editor.contains(range.startContainer)) {
                if (e.target === editor) return;    // WebKit handles it itself
                range = document.createRange();
                range.selectNodeContents(editor);
                range.collapse(false);
                const last = findLastTextNode(editor);
                if (last && !(editor.lastElementChild && !editor.lastElementChild.contains(last))) {
                    range.setStart(last, last.length);
                    range.collapse(true);
                }
            }
            e.preventDefault();
            editor.focus({ preventScroll: true });
            const selection = window.getSelection();
            if (e.shiftKey && selection.anchorNode) {
                selection.extend(range.startContainer, range.startOffset);
            } else {
                selection.removeAllRanges();
                selection.addRange(range);
            }
        });
    }

    // ---- page breaks: an ordinary paragraph that starts on a new page

    function hasPageBreak(block) {
        return !!block && block.nodeType === 1 &&
            /break-before:\\s*(always|page)/.test(block.getAttribute('style') || '');
    }

    function removePageBreak(block) {
        block.style.removeProperty('page-break-before');
        block.style.removeProperty('break-before');
        if (!block.getAttribute('style')) block.removeAttribute('style');
    }

    function blockAtCaret() {
        const editor = document.getElementById('editor');
        const selection = window.getSelection();
        let node = selection.anchorNode;
        if (node === editor) node = editor.childNodes[selection.anchorOffset] || editor.lastChild;
        while (node && node !== editor) {
            if (node.nodeType === 1 && /^(P|DIV|LI|H[1-6]|BLOCKQUOTE|PRE)$/.test(node.nodeName)) {
                return node;
            }
            node = node.parentNode;
        }
        return null;
    }

    function insertPageBreak() {
        const editor = document.getElementById('editor');
        const selection = window.getSelection();
        if (!selection.rangeCount || !editor.contains(selection.anchorNode)) return false;

        let table = null;
        for (let n = selection.anchorNode; n && n !== editor; n = n.parentNode) {
            if (n.nodeName === 'TABLE') table = n;
        }
        let block;
        if (table) {
            // A page cannot start inside a cell, so start it after the table
            block = document.createElement('div');
            block.innerHTML = '<br>';
            table.after(block);
            selection.collapse(block, 0);
        } else {
            window.isUndoRedo = true;       // splitting + breaking is one undo step
            document.execCommand('insertParagraph');
            window.isUndoRedo = false;
            block = blockAtCaret();
        }
        if (!block) return false;
        block.style.setProperty('page-break-before', 'always');
        editor.dispatchEvent(new Event('input', { bubbles: true }));
        paginate();
        const rect = caretRect();
        if (rect && pageLayout.side) {
            if (rect.left < 0 || rect.left > window.innerWidth ||
                rect.top < 0 || rect.bottom > window.innerHeight) {
                showPages(pageAt(rect.left, rect.top), 0, 'smooth');
            }
        } else if (rect && (rect.top < 0 || rect.bottom > window.innerHeight)) {
            window.scrollBy(0, rect.top - window.innerHeight / 3);
        }
        return true;
    }

    function setupPageBreakKeys(editor) {
        // Backspace at the very start of a page removes its page break
        editor.addEventListener('keydown', function(e) {
            const selection = window.getSelection();
            if (e.key !== 'Backspace' || !selection.isCollapsed) return;
            const block = blockAtCaret();
            if (!hasPageBreak(block)) return;
            const before = document.createRange();
            before.setStart(block, 0);
            before.setEnd(selection.anchorNode, selection.anchorOffset);
            if (before.toString() || before.cloneContents().querySelector('img,table,br')) return;
            e.preventDefault();
            removePageBreak(block);
            editor.dispatchEvent(new Event('input', { bubbles: true }));
        });
        // Enter copies the paragraph's style; the new paragraph must not start
        // yet another page. Runs before the undo state is saved.
        editor.addEventListener('input', function(e) {
            if (e.inputType !== 'insertParagraph') return;
            const block = blockAtCaret();
            if (hasPageBreak(block) && hasPageBreak(block.previousElementSibling)) {
                removePageBreak(block);
            }
        }, true);
    }

    // ---- saving the whole page (MHTML): other programs should see a plain document

    function beginPlainExport() {
        pageLayout.export = { on: pageLayout.on, x: window.scrollX, y: window.scrollY };
        setPageView(false);
        document.getElementById('pages').textContent = '';
        pageLayout.pages = 0;
        return true;
    }

    function endPlainExport() {
        const saved = pageLayout.export;
        if (!saved) return;
        pageLayout.export = null;
        setPageView(saved.on);
        window.scrollTo(saved.x, saved.y);
    }

    setPageSetup(%(metrics)s, %(rule)s);
    pageLayout.on = %(on)s;
    document.documentElement.classList.toggle('page-view', pageLayout.on);

    document.addEventListener('DOMContentLoaded', function() {
        const editor = document.getElementById('editor');
        const sheet = document.getElementById('sheet');
        setupSheetClicks(editor, sheet);
        setupPageBreakKeys(editor);
        setupPageTurning();
        setupTabStops(editor);
        new MutationObserver(schedulePagination).observe(editor,
            { childList: true, subtree: true, characterData: true, attributes: true });
        editor.addEventListener('load', schedulePagination, true);  // images
        let height = window.innerHeight;
        window.addEventListener('resize', function() {
            const rect = caretRect();
            const wasVisible = rect && rect.top >= 0 && rect.bottom <= height;
            height = window.innerHeight;
            updateZoom();
            // Do not leave the cursor below the edge of a window that became smaller
            const now = wasVisible && pageLayout.on && height ? caretRect() : null;
            if (now && now.bottom > height) window.scrollBy(0, now.bottom - height + 40);
            schedulePagination();
        });
        document.addEventListener('mousedown', () => { pageLayout.mouseDown = true; }, true);
        document.addEventListener('mouseup', function() {
            pageLayout.mouseDown = false;
            if (typeof isDragging === 'undefined' || !isDragging) return;
            const table = activeTable;
            setTimeout(() => placeDraggedTable(table), 0);  // once the drag has ended
        }, true);
        document.fonts.addEventListener('loadingdone', schedulePagination);
        document.addEventListener('selectionchange', reportPage);
        paginate();
    });
    """ % {
        "metrics": json.dumps(page_metrics(setup)),
        "rule": json.dumps(page_setup_to_css(setup)),
        "on": start_in_page_view,
    }
