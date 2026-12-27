#!/usr/bin/env python3
# tab_stops.py - left, center and right tab stops for the editor page
#
# CSS only knows evenly spaced tabs. But a tab always ends at the next multiple of
# its `tab-size`, so a tab whose tab-size is the exact place where it should end
# stops right there. layoutTabs() works out that place for every tab, from the
# stops of its paragraph and the text that follows it. Tabs stay ordinary tab
# characters, and saved documents look the same in any browser.
#
# A paragraph keeps its stops in data-tab-stops="left 72pt, right 400pt", measured
# from the page margin (or from the edge of the table cell).

DEFAULT_TAB_PT = 36.0   # half an inch, as in other word processors


def tab_stops_styles():
    """CSS for tabs"""
    return """
        #editor .Apple-tab-span { tab-size: %gpt; }    /* until layoutTabs() has run */
        .ruler-guide {
            position: fixed;
            top: 0;
            bottom: 0;
            width: 0;
            border-left: 1px dashed #3584e4;
            pointer-events: none;
            z-index: 1000;
        }
        @media print { .ruler-guide { display: none; } }
    """ % DEFAULT_TAB_PT


def tab_stops_js():
    """JavaScript that places tabs, edits tab stops and informs the ruler"""
    return """
    const DEFAULT_TAB = %g * 96 / 72;
    const PARAGRAPH = /^(P|DIV|LI|UL|OL|DL|DT|DD|H[1-6]|BLOCKQUOTE|PRE|TABLE|TBODY|THEAD|TFOOT|TR|TD|TH|CAPTION|FIGURE|HR|SECTION|ARTICLE|CENTER)$/;
    let tabObserver = null;
    let keptTabStops = null;        // while a command replaces paragraph elements

    // The paragraph a node belongs to; #editor for text outside any paragraph
    function paragraphOf(node) {
        const editor = document.getElementById('editor');
        while (node && node !== editor && !PARAGRAPH.test(node.nodeName)) node = node.parentNode;
        return node;
    }

    function readTabStops(block) {      // [{pos, type}] in points, sorted
        const stops = [];
        for (const item of (block.getAttribute('data-tab-stops') || '').split(',')) {
            const m = item.trim().match(/^(left|center|right)\\s+([\\d.]+)pt$/);
            if (m) stops.push({ type: m[1], pos: parseFloat(m[2]) });
        }
        return stops.sort((a, b) => a.pos - b.pos);
    }

    function writeTabStops(block, stops) {
        if (stops.length) {
            stops.sort((a, b) => a.pos - b.pos);
            block.setAttribute('data-tab-stops',
                stops.map(s => s.type + ' ' + Math.round(s.pos * 100) / 100 + 'pt').join(', '));
        } else {
            block.removeAttribute('data-tab-stops');
        }
    }

    // Screen pixels per CSS pixel of the document
    function editorScale() {
        const editor = document.getElementById('editor');
        const style = getComputedStyle(editor);
        const width = parseFloat(style.width) + (style.boxSizing === 'border-box' ? 0 :
            parseFloat(style.paddingLeft) + parseFloat(style.paddingRight));
        return editor.getBoundingClientRect().width / width;
    }

    function contentBox(element, rect, scale) {
        const style = getComputedStyle(element);
        const side = name => (parseFloat(style['padding' + name]) +
                              parseFloat(style['border' + name + 'Width'])) * scale;
        return { left: rect.left + side('Left'), right: rect.right - side('Right') };
    }

    // The area tab stops are measured in: the page, table cell or text column
    // around the paragraph, at the given screen position
    function tabArea(block, x, scale) {
        const editor = document.getElementById('editor');
        let area = block;
        while (area !== editor && !/^(TD|TH)$/.test(area.nodeName) &&
               !(parseInt(area.style.columnCount) > 1)) area = area.parentNode;
        const box = contentBox(area, area.getBoundingClientRect(), scale);
        if (area === editor && pageLayout.side) {       // the page of the row it is on
            const shift = pageOrigin(pageAt(x, 0)).x * scale;
            box.left += shift;
            box.right += shift;
        }
        const columns = area === editor ? 1 : parseInt(area.style.columnCount) || 1;
        if (columns > 1) {
            const gap = parseFloat(getComputedStyle(area).columnGap);
            const space = (isNaN(gap) ? parseFloat(getComputedStyle(area).fontSize) : gap) * scale;
            const width = (box.right - box.left - space * (columns - 1)) / columns;
            const column = Math.min(columns - 1, Math.max(0,
                Math.floor((x - box.left) / (width + space))));
            box.left += column * (width + space);
            box.right = box.left + width;
        }
        return box;
    }

    // The part of a paragraph (it may continue on other pages or in other text
    // columns) that a line is in
    function paragraphBox(block, line, area, scale) {
        const rects = block.getClientRects();
        let rect = block.getBoundingClientRect();
        for (const r of rects) {
            if (line.left >= r.left - 1 && line.left <= r.right + 1 &&
                line.top >= r.top - 1 && line.top <= r.bottom + 1) { rect = r; break; }
        }
        const box = contentBox(block, rect, scale);
        return { left: Math.max(box.left, area.left), right: Math.min(box.right, area.right) };
    }

    // All tabs of a paragraph, grouped by the lines that <br> or nested blocks end
    function tabLines(block) {
        const lines = [];
        let line = [], after = null;
        const endLine = function(node) {
            if (after) after.end = node;
            if (line.length) lines.push(line);
            line = [];
            after = null;
        };
        const visit = function(parent) {
            for (const node of Array.from(parent.childNodes)) {
                if (node.nodeType !== 1) continue;
                if (node.nodeName === 'BR' || PARAGRAPH.test(node.nodeName)) {
                    endLine(node);
                } else if (node.className === 'Apple-tab-span' && /^\\t+$/.test(node.textContent)) {
                    for (const span of splitTabs(node)) {
                        if (after) after.end = span;
                        after = { span: span, end: null, done: false };
                        line.push(after);
                    }
                } else {
                    visit(node);
                }
            }
        };
        visit(block);
        endLine(null);
        return lines;
    }

    // WebKit may put several tabs in one element, but each needs its own size
    function splitTabs(span) {
        const count = span.textContent.length;
        if (count === 1) return [span];
        const selection = window.getSelection();
        const caret = selection.isCollapsed && span.contains(selection.anchorNode)
            ? (selection.anchorNode.nodeType === 3 ? selection.anchorOffset : count) : -1;
        const spans = [span];
        span.textContent = '\\t';
        for (let i = 1; i < count; i++) {
            const next = span.cloneNode(true);
            spans[i - 1].after(next);
            spans.push(next);
        }
        if (caret >= 0) {
            selection.collapse(spans[Math.max(0, caret - 1)].firstChild, Math.min(caret, 1));
        }
        return spans;
    }

    function layoutTabs(blocks) {
        const editor = document.getElementById('editor');
        if (pageLayout.export || !window.innerWidth || !window.innerHeight) return;
        const scale = editorScale();
        if (!(scale > 0)) return;

        const work = [];
        for (const block of blocks) {
            if (block.nodeName === 'PRE' || !editor.contains(block)) continue;
            const lines = tabLines(block);
            if (!lines.length) continue;
            const style = getComputedStyle(block);
            work.push({
                block: block, lines: lines,
                stops: readTabStops(block).map(s => ({ type: s.type, pos: s.pos * 96 / 72 })),
                rtl: style.direction === 'rtl',
                justify: style.textAlign === 'justify',
                floating: /center|right|end/.test(style.textAlign) &&
                          !(style.direction === 'rtl' && /right|end/.test(style.textAlign)),
                indent: parseFloat(style.textIndent) || 0,
                gap: parseFloat(style.fontSize) * 0.2       // narrower tabs are skipped
            });
        }
        if (!work.length) return;

        // Usually the tabs are still right, or can be corrected in place. That takes
        // one layout, which matters while typing in a long document.
        const changes = [];
        for (const item of work) {
            item.lines = item.lines.filter(line => !adjustTabs(item, line, scale, changes));
        }
        for (const [tab, size] of changes) tab.span.style.tabSize = size + 'px';

        // Otherwise close all tabs of the line first, so that text which only wrapped
        // because of an outdated tab is measured where it belongs
        for (const item of work) for (const line of item.lines) for (const tab of line) {
            tab.span.style.tabSize = '1px';
        }
        // Each round places the tabs of one visual line per paragraph line; usually
        // that is all of them. Reading and writing is separated: one layout per round.
        for (let round = 0; round < 12; round++) {
            const sizes = [];
            for (const item of work) for (const line of item.lines) {
                const first = line.findIndex(tab => !tab.done);
                if (first >= 0) placeTabs(item, line, first, scale, sizes);
            }
            if (!sizes.length) break;
            for (const [tab, size] of sizes) tab.span.style.tabSize = size + 'px';
        }
        // Justified lines are stretched after tabs are placed; correct for that
        for (let round = 0; round < 4; round++) {
            const sizes = [];
            for (const item of work) if (item.justify) for (const line of item.lines) {
                for (const tab of line) {
                    if (!tab.goal) continue;
                    const rect = tab.span.getClientRects()[0];
                    if (!rect) continue;
                    const area = tabArea(item.block, rect.left, scale);
                    const end = (item.rtl ? area.right - rect.left : rect.right - area.left) / scale;
                    const size = tab.size + tab.goal - end;
                    if (Math.abs(tab.goal - end) > 0.7 && size > 1) sizes.push([tab, size]);
                }
            }
            if (!sizes.length) break;
            for (const [tab, size] of sizes) {
                tab.size = Math.round(size * 100) / 100;
                tab.span.style.tabSize = tab.size + 'px';
            }
        }
        for (const item of work) for (const line of item.lines) for (const tab of line) {
            if (!tab.done) tab.span.style.tabSize = '';
        }
        if (tabObserver) tabObserver.takeRecords();     // these were our own changes
    }

    // Place tabs without closing them first. Returns false if that is not reliable.
    function adjustTabs(item, line, scale, changes) {
        const sizes = [];
        placeTabs(item, line, 0, scale, sizes);
        const right = tab => tab.goal
            ? tab.span.style.tabSize && Math.abs(tab.at - tab.goal) < 0.7
            : tab.span.style.tabSize === '1px';
        const wraps = line.some(tab => tab.wraps);
        if (line.every(tab => tab.done && (tab.type === 'left' || !tab.wraps)) &&
            (!wraps || line.every(right))) {
            if (!line.every(right)) changes.push(...sizes);
            return true;
        }
        for (const tab of line) tab.done = false;
        return false;
    }

    // Place the tabs that share a visual line with line[first]
    function placeTabs(item, line, first, scale, sizes) {
        const rectOf = tab => tab.span.getClientRects()[0];
        const start = rectOf(line[first]);
        if (!start) {                               // not displayed
            for (const tab of line) tab.done = true;
            return;
        }
        const page = pageLayout.side ? pageAt(start.left, 0) : 0;
        const sameLine = r => r.top < start.bottom - 1 && r.bottom > start.top + 1 &&
                              (!pageLayout.side || pageAt(r.left, 0) === page);
        const area = tabArea(item.block, start.left, scale);
        const box = paragraphBox(item.block, start, area, scale);
        // Distances run from the side where the text starts
        const near = r => (item.rtl ? area.right - r.right : r.left - area.left) / scale;
        const far = r => (item.rtl ? area.right - r.left : r.right - area.left) / scale;
        const offset = (item.rtl ? area.right - box.right : box.left - area.left) / scale;
        const limit = offset + (box.right - box.left) / scale - 0.75;   // rounding must not wrap

        let shift = 0;      // a centered line does not start at the paragraph's edge
        if (item.floating) {
            const range = document.createRange();
            range.selectNodeContents(item.block);
            let edge = near(start);
            for (const r of range.getClientRects()) {
                if (r.width && sameLine(r)) edge = Math.min(edge, near(r));
            }
            shift = edge - offset - (first === 0 ? item.indent : 0);
        }

        let moved = 0;      // how far earlier tabs push the rest of the line
        for (let i = first; i < line.length; i++) {
            const tab = line[i];
            const rect = i === first ? start : rectOf(tab);
            if (!rect || !sameLine(rect)) break;
            const from = near(rect) - shift + moved;
            if (i > first && from > limit) break;   // wraps, measure it there

            // The text up to the next tab
            const range = document.createRange();
            range.setStartAfter(tab.span);
            if (tab.end) range.setEndBefore(tab.end); else range.setEndAfter(item.block.lastChild);
            let width = 0;
            tab.wraps = false;
            for (const r of range.getClientRects()) {
                if (sameLine(r)) width = Math.max(width, far(r) - far(rect));
                else if (r.width) tab.wraps = true;
            }

            let stop = item.stops.find(s => s.pos > from + item.gap);
            if (!stop) {
                const next = (Math.floor((from + item.gap) / DEFAULT_TAB + 1e-6) + 1) * DEFAULT_TAB;
                stop = { type: 'left', pos: next };
            }
            // A space at the end is cut off at the edge of the line, so its width is
            // only known with the tab closed
            if (stop.type !== 'left' && /\\s$/.test(range.toString())) tab.wraps = true;
            const pos = Math.min(stop.pos, limit);
            let end = pos;
            if (stop.type === 'right') end = pos - width;
            if (stop.type === 'center') end = Math.min(pos - width / 2, limit - width);

            const fits = end > from + item.gap;
            tab.done = true;
            tab.type = stop.type;
            tab.at = far(rect) - shift;
            tab.goal = fits ? end : 0;
            tab.size = fits ? Math.round((end - offset) * 100) / 100 : 1;
            sizes.push([tab, tab.size]);
            if (fits) moved += end - from - rect.width / scale;
        }
    }

    function layoutAllTabs() {
        const editor = document.getElementById('editor');
        if (!editor) return;
        const blocks = new Set();
        for (const span of editor.getElementsByClassName('Apple-tab-span')) {
            blocks.add(paragraphOf(span));
        }
        layoutTabs(blocks);
    }

    // Only the paragraphs that changed
    function layoutChangedTabs(records) {
        const editor = document.getElementById('editor');
        if (!records.length || !editor.getElementsByClassName('Apple-tab-span').length) return;
        const blocks = new Set();
        const addTabsIn = function(node) {
            if (!node.getElementsByClassName) return;
            for (const span of node.getElementsByClassName('Apple-tab-span')) {
                blocks.add(paragraphOf(span));
            }
        };
        for (const record of records) {
            const node = record.target;
            if (!editor.contains(node)) continue;
            if (node !== editor) {
                blocks.add(paragraphOf(node));
                if (record.type === 'attributes') addTabsIn(node);
            }
            for (const added of record.addedNodes) {
                if (!editor.contains(added)) continue;
                blocks.add(paragraphOf(added));
                addTabsIn(added);
            }
        }
        // Text directly in #editor is laid out only if it has tabs of its own
        layoutTabs(blocks);
    }

    // ---- editing tab stops

    function selectedParagraphs() {
        const editor = document.getElementById('editor');
        const selection = window.getSelection();
        if (!selection.rangeCount || !editor.contains(selection.anchorNode)) return [];
        const range = selection.getRangeAt(0);
        const blocks = new Set();
        let node = range.startContainer;
        if (node === editor) node = editor.childNodes[range.startOffset] || editor.lastChild;
        while (node && node.firstChild && /^(TABLE|TBODY|THEAD|TR|UL|OL)$/.test(node.nodeName)) {
            node = node.firstChild;
        }
        if (node) blocks.add(paragraphOf(node));
        if (!range.collapsed) {
            const walker = document.createTreeWalker(range.commonAncestorContainer,
                NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
            while (walker.nextNode()) {
                const n = walker.currentNode;
                if (n.nodeType === 1 ? n.nodeName !== 'BR' : !n.data.trim()) continue;
                if (!range.intersectsNode(n)) continue;
                if (n === range.endContainer && range.endOffset === 0) continue;
                const block = paragraphOf(n);
                // A selection up to the start of a line does not include that line
                if (n.nodeName === 'BR' && block === range.endContainer && range.endOffset === 0) continue;
                blocks.add(block);
            }
        }
        return Array.from(blocks);
    }

    // Change the stops of all selected paragraphs; change(stops) returns the new list
    function changeTabStops(change) {
        const editor = document.getElementById('editor');
        let blocks = selectedParagraphs();
        if (blocks.includes(editor)) {
            window.isUndoRedo = true;           // one undo step together with the stops
            document.execCommand('formatBlock', false, 'div');
            window.isUndoRedo = false;
            blocks = selectedParagraphs().filter(block => block !== editor);
        }
        if (!blocks.length) return false;
        for (const block of blocks) writeTabStops(block, change(readTabStops(block)));
        editor.dispatchEvent(new Event('input', { bubbles: true }));
        reportRuler();
        return true;
    }

    // Positions in points; from = null adds a stop, to = null removes one
    function moveTabStop(from, to, type) {
        const at = pos => stop => pos === null || Math.abs(stop.pos - pos) > 0.5;
        return changeTabStops(function(stops) {
            stops = stops.filter(at(from)).filter(at(to));
            if (to !== null) stops.push({ pos: to, type: type });
            return stops;
        });
    }

    function clearTabStops() {
        return changeTabStops(() => []);
    }

    // Turning a paragraph into a heading or list item creates a new element, which
    // would lose the stops
    const nativeExecCommand = document.execCommand.bind(document);
    document.execCommand = function(command, ...rest) {
        if (/^(formatBlock|insertUnorderedList|insertOrderedList|indent|outdent)$/i.test(command) &&
            document.querySelector('#editor [data-tab-stops]')) {
            keptTabStops = selectedParagraphs().map(readTabStops);
        }
        try {
            return nativeExecCommand(command, ...rest);
        } finally {
            restoreTabStops();
        }
    };

    function restoreTabStops() {
        if (!keptTabStops) return;
        const kept = keptTabStops;
        keptTabStops = null;
        const editor = document.getElementById('editor');
        const blocks = selectedParagraphs();
        if (!kept.length) return;
        blocks.forEach(function(block, i) {
            // Several paragraphs may have become one
            const stops = kept[Math.min(i, kept.length - 1)];
            if (block !== editor && stops.length && !block.hasAttribute('data-tab-stops')) {
                writeTabStops(block, stops);
            }
        });
    }

    // ---- the ruler above the page

    let lastRulerInfo = '';
    let rulerPending = false;

    function reportRuler() {
        if (rulerPending || !pageLayout.on) return;
        rulerPending = true;
        requestAnimationFrame(function() {
            rulerPending = false;
            const editor = document.getElementById('editor');
            const sheet = document.getElementById('sheet');
            if (!pageLayout.on || pageLayout.export || !window.innerWidth) return;
            const selection = window.getSelection();
            const inside = selection.focusNode && editor.contains(selection.focusNode);
            const block = inside ? selectedParagraphs()[0] : null;
            const page = sheet.getBoundingClientRect();
            const scale = editorScale();
            const round = value => Math.round(value * 100) / 100;
            const caret = inside ? caretRect() : null;
            const index = caret ? pageAt(caret.left, caret.top) : pageLayout.page - 1;
            page.x += pageOrigin(Math.max(0, index)).x * scale;     // the cursor's page
            const info = { left: round(page.left), scale: round(scale * 1000) / 1000,
                           areaLeft: null, areaWidth: null, rtl: false, stops: [] };
            if (block) {
                const area = tabArea(block, caret ? caret.left : 0, scale);
                info.areaLeft = round((area.left - page.left) / scale * 0.75);
                info.areaWidth = round((area.right - area.left) / scale * 0.75);
                info.rtl = getComputedStyle(block).direction === 'rtl';
                info.stops = readTabStops(block);
            }
            const text = JSON.stringify(info);
            if (text === lastRulerInfo) return;
            lastRulerInfo = text;
            try {
                window.webkit.messageHandlers.rulerInfo.postMessage(text);
            } catch (e) {
                console.log('Could not update the ruler:', e);
            }
        });
    }

    // A line down the page while something on the ruler is dragged; null hides it
    function showRulerGuide(x) {
        let guide = document.querySelector('body > .ruler-guide');
        if (x === null) {
            if (guide) guide.remove();
            return;
        }
        if (!guide) {
            guide = document.createElement('div');
            guide.className = 'ruler-guide';
            document.body.appendChild(guide);
        }
        guide.style.left = x + 'px';
    }

    function setupTabStops(editor) {
        tabObserver = new MutationObserver(layoutChangedTabs);
        tabObserver.observe(editor,
            { childList: true, subtree: true, characterData: true, attributes: true,
              attributeFilter: ['style', 'data-tab-stops', 'dir', 'align', 'class', 'face', 'size'] });
        // Before the undo state is saved, so that it contains the final result
        editor.addEventListener('input', function() {
            restoreTabStops();
            layoutChangedTabs(tabObserver.takeRecords());
        }, true);
        let sized = window.innerWidth > 0;
        window.addEventListener('resize', function() {
            // Pages keep their width; they only wait for the window to be shown
            if (!pageLayout.on || !sized) layoutAllTabs();
            sized = window.innerWidth > 0;
            reportRuler();
        });
        document.fonts.addEventListener('loadingdone', layoutAllTabs);
        editor.addEventListener('load', layoutAllTabs, true);   // images
        window.addEventListener('scroll', reportRuler, { passive: true });
        document.addEventListener('selectionchange', reportRuler);
        // Printing from rich text view: place tabs for the paper, not for the window
        let printing = false;
        window.addEventListener('beforeprint', function() {
            if (pageLayout.on) return;
            printing = { x: window.scrollX, y: window.scrollY };
            setPageView(true);
        });
        window.addEventListener('afterprint', function() {
            if (!printing) return;
            setPageView(false);
            window.scrollTo(printing.x, printing.y);
            printing = false;
        });
        layoutAllTabs();
        reportRuler();
    }
    """ % DEFAULT_TAB_PT
