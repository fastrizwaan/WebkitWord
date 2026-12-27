#!/usr/bin/env python3
# auto_capitalize.py - capitalize the first letter of sentences while typing
import page_layout


def auto_capitalize_js(enabled):
    """JavaScript that capitalizes a letter typed at the start of a sentence"""
    return """
    const autoCapitalize = { on: %s, last: null, keepNext: false };
    // A period after these does not end a sentence
    const ABBREVIATIONS = new Set(('mr mrs ms dr prof sr jr st vs etc cf al ca approx dept est ' +
        'fig vol pp eds inc ltd co corp gen col capt lt sgt rev hon mt ave blvd ' +
        'jan feb mar apr jun jul aug sep sept oct nov dec').split(' '));

    // Text before a position, back to the start of its paragraph or line
    function textBefore(node, offset, limit) {
        const editor = document.getElementById('editor');
        let text = node.data.slice(0, offset);
        while (text.length < limit) {
            while (!node.previousSibling) {
                node = node.parentNode;
                if (!node || node === editor || PARAGRAPH.test(node.nodeName)) return text;
            }
            node = node.previousSibling;
            while (node.nodeType === 1 && node.lastChild && !PARAGRAPH.test(node.nodeName)) {
                node = node.lastChild;
            }
            if (node.nodeType === 1 && (node.nodeName === 'BR' || PARAGRAPH.test(node.nodeName))) {
                return node.nodeName === 'BR' ? '\\n' + text : text;
            }
            if (node.nodeType === 3) text = node.data + text;
        }
        return text;
    }

    function startsSentence(before) {
        before = before.replace(/[\\u200b\\ufeff]/g, '');
        if (/^\\s*["'\\u2018\\u201c\\u00ab(\\[\\u00bf\\u00a1]*$/.test(before)) return !before.includes('\\n');
        const end = before.match(/(\\S*?)([.!?]+)["'\\u2019\\u201d\\u00bb)\\]]*\\s+["'\\u2018\\u201c\\u00ab(\\[\\u00bf\\u00a1]*$/);
        if (!end) return false;
        if (end[2] !== '.') return !/^\\.+$/.test(end[2]);       // not after "..."
        const word = end[1].replace(/^["'\\u2018\\u201c\\u00ab(\\[]+/, '');
        // Not after "e.g.", an initial like "J." or an abbreviation. "I" is a word.
        if (/\\./.test(word) || (/^[^\\W\\d_]$/.test(word) && word !== 'I')) return false;
        return !ABBREVIATIONS.has(word.toLowerCase());
    }

    // Runs before the undo state is saved, so the letter is one undo step
    function capitalizeTyped(e) {
        const a = autoCapitalize;
        if (!/^(insert|delete)/.test(e.inputType || '')) return;    // formatting
        const selection = window.getSelection();
        const node = selection.anchorNode;
        const last = a.last;
        a.last = null;
        if (last && e.inputType === 'deleteContentBackward') {
            a.keepNext = true;              // removed the capital: the user wants it small
            return;
        }
        const keep = a.keepNext;
        a.keepNext = false;
        if (!a.on || keep || e.inputType !== 'insertText' || !e.data || !selection.isCollapsed ||
            !node || node.nodeType !== 3) return;
        const offset = selection.anchorOffset;
        const letter = e.data;
        const capital = letter.toLocaleUpperCase();
        if (letter.length !== 1 || capital === letter || capital.length !== 1 ||
            node.data.slice(offset - 1, offset) !== letter ||
            node.parentElement.closest('pre, code')) return;
        if (!startsSentence(textBefore(node, offset - 1, 80))) return;
        node.replaceData(offset - 1, 1, capital);
        selection.collapse(node, offset);
        a.last = capital;
    }

    document.addEventListener('DOMContentLoaded', function() {
        document.getElementById('editor').addEventListener('input', capitalizeTyped, true);
    });
    """ % ("true" if enabled else "false")


def set_auto_capitalize(self, enabled):
    """Turn automatic capitals on or off in all windows and remember it"""
    self.auto_capitalize = enabled
    for win in self.windows:
        self.execute_js(win, f"autoCapitalize.on = {'true' if enabled else 'false'};")
    page_layout.save_view_settings(auto_capitalize=enabled)
