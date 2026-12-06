#!/usr/bin/env python3
"""
Pieces of the siddurim on Hebrew Wikisource (CC BY-SA), turned into the segments the site's siddur
reads (siddur.js): plain HTML with <b>, <small> and <br> only.

  - a <small> run is an instruction ("בעשי"ת:", "נוסח פולין:") or quietly-said text — siddur.js tells them
    apart by the vowel points, exactly as with Sefaria's text;
  - verse references, source lines, verse numbers, footnote marks and the page's own headings are left out;
  - each paragraph (<p>, a box, a table row group…) is one segment; a line break inside it stays <br>.

Used by siddur_sefaria.py for pieces whose Sefaria edition is not free for a site with ads.
"""
import re, time, urllib.parse
from html.parser import HTMLParser

API = 'https://he.wikisource.org/w/api.php?action=parse&prop=text&disableeditsection=1&format=json&page='
_PAGES = {}

def page_html(U, title):
    if title not in _PAGES:
        d = U.http_json(API + urllib.parse.quote(title))
        _PAGES[title] = (((d.get('parse') or {}).get('text') or {}).get('*')) or ''
        time.sleep(1)                       # Wikisource asks for gentle use
    return _PAGES[title]

_HEAD = re.compile(r'<div class="mw-heading mw-heading(\d)"><h\d[^>]*\bid="([^"]*)"')

def section(html, anchor=None, deep=True, until=None):
    """The HTML under the heading whose id is `anchor` (None: the whole page, from the first heading).
    deep: up to the next heading of the same or a higher level (sub-headings included);
    otherwise up to the next heading of any level. until: stop at the heading with this id instead."""
    heads = [(m.start(), int(m.group(1)), m.group(2), m.end()) for m in _HEAD.finditer(html)]
    if anchor is None:
        start, level, body_from = -1, 1, 0          # the whole page
    else:
        hit = [h for h in heads if h[2] == anchor]
        if not hit: return ''
        start, level, _, end = hit[0]
        body_from = html.find('</div>', end) + 6
    stop = len(html)
    for pos, lvl, hid, _ in heads:
        if pos <= start: continue
        if until is not None:
            if hid == until: stop = pos; break
            continue
        if not deep or lvl <= level: stop = pos; break
    if anchor is None and until is None: stop = len(html)
    return html[body_from:stop]

# --------------------------------------------------------------------------- HTML -> segments
BLOCK = {'p', 'div', 'dl', 'dd', 'dt', 'center', 'table', 'tbody', 'ul', 'ol', 'li', 'blockquote', 'h2', 'h3', 'h4', 'h5'}
VOID = {'br', 'img', 'hr', 'link', 'meta', 'wbr', 'input'}

def _style(attrs):
    return (dict(attrs).get('style') or '').replace(' ', '').lower()

class _Conv(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []          # (tag, kind) kind: 'skip' | 'small' | 'b' | 'heading' | None
        self.segs, self.cur = [], []

    def _skipping(self): return any(k == 'skip' for _, k in self.stack)
    def _small(self): return any(k == 'small' for _, k in self.stack)
    def _bold(self): return any(k == 'b' for _, k in self.stack)

    def _flush(self):
        if self.cur: self.segs.append(self.cur); self.cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs); st = _style(attrs); cls = a.get('class') or ''
        if tag in VOID:
            if tag == 'br' and not self._skipping(): self.cur.append(('BR', None, None))
            return
        kind = None
        if 'mw-heading' in cls:
            kind = 'small'                       # a sub-heading: its own short line ("אבות")
        elif tag in ('sup', 'style', 'script') or 'toc' in cls.split() or 'reference' in cls \
           or 'mw-references' in cls or 'references' in cls.split() or 'mw-editsection' in cls \
           or 'color:gray' in st or 'font-size:0.6em' in st or 'float:' in st \
           or (tag == 'font' and (a.get('color') or '').lower() == 'green'):
            kind = 'skip'
        elif tag == 'small' or 'narkisim' in st or 'font-size:83%' in st or 'font-size:80%' in st or 'font-size:75%' in st:
            kind = 'small'
        elif tag in ('b', 'strong'):
            kind = 'b'
        if tag in BLOCK and not self._skipping(): self._flush()
        if tag == 'tr' and not self._skipping() and self.cur: self.cur.append(('BR', None, None))
        self.stack.append((tag, kind))

    def handle_endtag(self, tag):
        # close up to the matching tag (tolerant of unbalanced HTML)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        else:
            return
        if tag in BLOCK and not self._skipping(): self._flush()
        if tag == 'td' and not self._skipping(): self.cur.append(('T', ' ', (False, False)))

    def handle_data(self, data):
        if self._skipping() or not data: return
        self.cur.append(('T', data, (self._small(), self._bold())))

def _render(toks):
    out, small, bold = [], False, False
    def close():
        nonlocal small, bold
        if bold: out.append('</b>'); bold = False
        if small: out.append('</small>'); small = False
    for k, t, fmt in toks:
        if k == 'BR':
            close(); out.append('<br>'); continue
        s, b = fmt
        if not t.strip():                         # spaces don't open or close formatting
            out.append(' '); continue
        if (s, b) != (small, bold):
            close()
            if s: out.append('<small>'); small = True
            if b: out.append('<b>'); bold = True
        out.append(t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))
    close()
    h = ''.join(out)
    h = re.sub(r'[ \t\r\n    ]+', ' ', h)
    h = re.sub(r'</small>(\s*)<small>', r'\1', h); h = re.sub(r'</b>(\s*)<b>', r'\1', h)
    h = re.sub(r'\s*<br>\s*', '<br>', h)
    h = re.sub(r'(<br>)+', '<br>', h)
    h = re.sub(r'^(<br>)+|(<br>)+$', '', h).strip()
    return h

HEB = re.compile(r'[א-ת]')
NIQQUD = re.compile('[ְ-ּ]')

def segments(fragment, U=None):
    """HTML fragment of a Wikisource page -> [segment html]."""
    p = _Conv(); p.feed(fragment); p.close(); p._flush()
    out = []
    for toks in p.segs:
        h = _render(toks)
        if not HEB.search(h): continue
        if '·' in h and not NIQQUD.search(h): continue          # a page's navigation line ("<< · פרק שירה · א · >>")
        out.append(U.safe_html(h) if U else h)
    return out

def piece(U, title, anchor=None, deep=True, until=None):
    return segments(section(page_html(U, title), anchor, deep, until), U)
