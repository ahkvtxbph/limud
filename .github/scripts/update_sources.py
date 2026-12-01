#!/usr/bin/env python3
"""
Refreshes the texts the site keeps locally (in _includes/) from Sefaria.

  Tehillim ............. _includes/tehillim-text.json
  Birkat HaMazon ....... _includes/birkat-ashkenaz.json, birkat-sefard.json, birkat-edot.json
  Halacha Yomit ........ _includes/halacha-text-oc.json / -yd / -eh / -cm / -kitzur.json
                         _includes/halacha-manifest.json  (simanim, se'if counts, topics, versions)
                         _includes/halacha-schedule.json  (which halacha is learned on which date)
  Arukh HaShulchan, Mishnah + Bartenura, Rambam, Tanakh + Rashi + Onkelos
                         _includes/src-*.json + data-*.json (see update_library.py)
  Siddur, Yemenite (Baladi) — from Hebrew Wikisource
                         _includes/src-siddur-baladi.json + data-siddur-baladi.json (see siddur_baladi.py)
  Siddurim from Sefaria (Ashkenaz, Sefard, Edot HaMizrach, Chabad) — free editions only
                         _includes/src-siddur-<key>*.json + data-siddur-<key>*.json (see siddur_sefaria.py)
                         _includes/src-schedule.json       (daily-learning dates for those pages)

A file is rewritten only when its TEXT really changed, so an unchanged source leaves no diff.
Run by .github/workflows/update-sources.yml (weekly); can also be run by hand:
    python3 .github/scripts/update_sources.py               # from the Sefaria API
    python3 .github/scripts/update_sources.py --schedule-only
Writes a short Hebrew report (for the pull request) to $REPORT_FILE (default: update-report.md).
"""
import hashlib, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
INC = os.path.join(ROOT, '_includes')
API = 'https://www.sefaria.org/api'
TODAY = date.today().isoformat()

BIRKAT = [
    ('ashkenaz', 'Siddur Ashkenaz, Berachot, Birkat HaMazon', 'נוסח אשכנז'),
    ('sefard',   'Siddur Sefard, Birchat HaMazon, Birchat HaMazon', 'נוסח ספרד'),
    ('edot',     'Siddur Edot HaMizrach, Post Meal Blessing', 'נוסח עדות המזרח'),
]
# key, Sefaria title, Hebrew name, published file (root wrapper)
BOOKS = [
    ('oc',     'Shulchan Arukh, Orach Chayim',   'שולחן ערוך — אורח חיים'),
    ('yd',     "Shulchan Arukh, Yoreh De'ah",    'שולחן ערוך — יורה דעה'),
    ('eh',     'Shulchan Arukh, Even HaEzer',    'שולחן ערוך — אבן העזר'),
    ('cm',     'Shulchan Arukh, Choshen Mishpat','שולחן ערוך — חושן משפט'),
    ('kitzur', 'Kitzur Shulchan Arukh',          'קיצור שולחן ערוך'),
]
CALENDAR_ITEMS = ['Halakhah Yomit']                      # -> _includes/halacha-schedule.json
OTHER_CALENDAR_ITEMS = ['Arukh HaShulchan Yomi', 'Daily Mishnah', 'Daily Rambam', 'Daily Rambam (3 Chapters)',
                        'Tanakh Yomi', '929', 'Daf Yomi', 'Yerushalmi Yomi', 'Tanya Yomi',
                        'Parashat Hashavua', 'Halakhah Yomit']   # -> _includes/src-schedule.json (+ data-schedule.json)
SCHEDULE_DAYS_BACK, SCHEDULE_DAYS_AHEAD = 7, 120

report = []          # lines for the pull-request description
problems = []        # anything that needs a human look

# ---------------------------------------------------------------- helpers
def retry_wait(e, a):
    """How long to wait before trying again. "429 Too Many Requests" (the server asks us to slow down): wait
    as long as it says, or 30s, 60s, 120s … ; other errors: a few seconds."""
    import urllib.error
    if isinstance(e, urllib.error.HTTPError) and e.code in (429, 503):
        try: ra = int(e.headers.get('Retry-After') or 0)
        except Exception: ra = 0
        return max(5, min(600, ra)) if ra else 30 * 2 ** a
    return 3 + a * 5

def http_json(url, tries=6):
    for a in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'limood.org.il source updater (https://limood.org.il)'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if a == tries - 1: raise
            time.sleep(min(retry_wait(e, a), 300))

def texts_api(ref):
    """Same request the site makes: primary Hebrew version, text only."""
    url = f"{API}/v3/texts/{urllib.parse.quote(ref)}?version=hebrew&return_format=text_only"
    d = http_json(url)
    v = (d.get('versions') or [None])[0]
    if not v: raise RuntimeError('no Hebrew version for ' + ref)
    time.sleep(0.3)
    return v

def clean(s):
    """What the API's text_only gives for raw export HTML: <br> -> space, tags removed, trimmed."""
    if not isinstance(s, str): return s
    s = re.sub(r'<br\s*/?>', ' ', s)
    s = re.sub(r'<[^>]+>', '', s)
    return s.strip()

def flat(n, out=None):
    out = [] if out is None else out
    if isinstance(n, list):
        for x in n: flat(x, out)
    elif n is not None:
        out.append(n)
    return out

# ---------------------------------------------------------------- safe HTML
# Texts from Sefaria / Wikisource are shown with innerHTML, so before they are stored only plain
# formatting is kept: an allowlist of tags and attributes. Anything else (scripts, event handlers,
# links, frames, images…) is dropped; the text inside unknown tags stays.
SAFE_TAGS = {'b', 'i', 'u', 'em', 'strong', 'small', 'big', 'br', 'span', 'sup', 'sub', 'p', 'div',
             'h2', 'h3', 'h4', 'dl', 'dt', 'dd', 'ul', 'ol', 'li', 'table', 'tbody', 'tr', 'td', 'th'}
DROP_WITH_CONTENT = {'script', 'style', 'iframe', 'object', 'embed', 'noscript', 'template', 'svg', 'math', 'textarea', 'select'}
SAFE_ATTRS = {'class', 'id', 'lang', 'dir', 'data-w', 'data-n', 'style'}
_TAG = re.compile(r'<(/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s+[^\s=/>]+(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s"\'>]+))?)*)\s*(/?)>')
_ATTR = re.compile(r'([^\s=/>]+)(?:\s*=\s*("[^"]*"|\'[^\']*\'|[^\s"\'>]+))?')
_SAFE_STYLE = re.compile(r'^[\w\s\-:;.,%#()\'"]*$')

def _attr_ok(name, val):
    if name not in SAFE_ATTRS: return False
    if name == 'style':      # font sizes and families only — no url(), expression(), @import, escapes
        v = val.lower()
        return bool(_SAFE_STYLE.match(val)) and not any(x in v for x in ('url', 'expression', 'import', 'javascript', '\\', 'behavior'))
    return True

def safe_html(s):
    """Allowlist sanitizer; text that is already safe comes back unchanged (character for character)."""
    if not isinstance(s, str) or '<' not in s: return s
    s = re.sub(r'<!--.*?(-->|$)', '', s, flags=re.S)
    for t in DROP_WITH_CONTENT:
        s = re.sub(rf'<{t}\b.*?(</{t}\s*>|$)', '', s, flags=re.S | re.I)
    out, pos = [], 0
    for m in _TAG.finditer(s):
        out.append(s[pos:m.start()].replace('<', '&lt;'))
        pos = m.end()
        close, tag, attrs, selfclose = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
        if tag not in SAFE_TAGS: continue
        pairs = [(a.group(1).lower(), a.group(2)) for a in _ATTR.finditer(attrs)]
        if close: out.append(f'</{m.group(2)}>' if not attrs.strip() else f'</{tag}>'); continue
        if all(_attr_ok(n, (v or '').strip('"\'')) for n, v in pairs):
            out.append(m.group(0)); continue                          # nothing to remove: keep as is
        kept = ''.join(f' {n}={v}' if v is not None else f' {n}' for n, v in pairs if _attr_ok(n, (v or '').strip('"\'')))
        out.append(f'<{tag}{kept}{" /" if selfclose else ""}>')
    out.append(s[pos:].replace('<', '&lt;'))
    return ''.join(out)

def dumps(obj):
    # one item per line, so a change shows up in GitHub as a change of just that line
    s = json.dumps(obj, ensure_ascii=False, indent=0, separators=(',', ':'))
    # the files are pulled into pages by Jekyll: Liquid tags or a closing </script> would break them
    if '{{' in s or '{%' in s:
        raise RuntimeError('text contains characters that would break the page ({{ or {%)')
    return s.replace('</', '<\\/')     # same JSON, but safe inside a <script> block

def read_json(name):
    p = os.path.join(INC, name)
    if not os.path.exists(p): return None
    with open(p, encoding='utf-8') as f: return json.load(f)

def write_json(name, obj):
    with open(os.path.join(INC, name), 'w', encoding='utf-8') as f: f.write(dumps(obj))

def count_changes(old, new):
    a, b = flat(old or []), flat(new or [])
    n = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
    return n, len(a), len(b)

def first_diff(old, new):
    """(where, before, after) for the first changed piece, or None."""
    old, new = old or [], new or []
    nested = any(isinstance(x, list) for x in old + new)
    pairs = []
    if nested:   # simanim -> se'ifim
        for si in range(max(len(old), len(new))):
            a = old[si] if si < len(old) else []
            b = new[si] if si < len(new) else []
            for k in range(max(len(a), len(b))):
                pairs.append((f'סימן {si + 1} סעיף {k + 1}', a[k] if k < len(a) else '(אין)', b[k] if k < len(b) else '(אין)'))
    else:
        for k in range(max(len(old), len(new))):
            pairs.append((f'קטע {k + 1}', old[k] if k < len(old) else '(אין)', new[k] if k < len(new) else '(אין)'))
    return next((p for p in pairs if p[1] != p[2]), None)

def around_change(a, b, n=70):
    """The two strings cut to a window around the first character where they differ."""
    a, b = str(a), str(b)
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    start = max(0, i - n // 2)
    cut = lambda s: ('…' if start else '') + s[start:start + n] + ('…' if len(s) > start + n else '')
    return cut(a), cut(b)

def save_if_changed(name, meta, text, label):
    old = read_json(name)
    if old is not None and old.get('text') == text and old.get('versionTitle') == meta.get('versionTitle'):
        return False
    if old is not None and old.get('versionTitle') and old.get('versionTitle') != meta.get('versionTitle'):
        problems.append(f"**{label}**: ספריא החליפה את המהדורה הראשית — מ־\"{old.get('versionTitle')}\" ל־\"{meta.get('versionTitle')}\" (רישיון: {meta.get('license')}). כדאי לבדוק לפני אישור.")
    n, a, b = count_changes(old.get('text') if old else None, text)
    line = f"- **{label}** (`_includes/{name}`): {n} קטעים השתנו" + (f" (היו {a}, עכשיו {b})" if a != b else '')
    d = first_diff(old.get('text') if old else None, text)
    if d:
        before, after = around_change(d[1], d[2])
        line += f"\n  - לדוגמה, {d[0]}:\n    - לפני: {before}\n    - אחרי: {after}"
    report.append(line)
    write_json(name, {**meta, 'downloaded': TODAY, 'text': text})
    return True

# ---------------------------------------------------------------- Tehillim + Birkat HaMazon
def update_tehillim():
    chapters, meta = [], None
    for c in range(1, 151):
        v = texts_api(f'Psalms.{c}')
        m = {'source': 'Sefaria — Psalms, "' + v.get('versionTitle', '') + '"', 'versionTitle': v.get('versionTitle'),
             'license': v.get('license'), 'versionSource': v.get('versionSource') or ''}
        meta = meta or m
        chapters.append([clean(x) if x is not None else '' for x in v.get('text') or []])
    if len(chapters) != 150 or len(chapters[118]) != 176:
        problems.append('**תהילים**: מבנה לא צפוי (מספר פרקים/פסוקים) — הקובץ לא עודכן.')
        return
    save_if_changed('tehillim-text.json', meta, chapters, 'תהילים')

def update_birkat():
    for key, ref, label in BIRKAT:
        v = texts_api(ref)
        segs = [clean(s) for s in flat(v.get('text'))]
        if len(segs) < 20:
            problems.append(f'**ברכת המזון — {label}**: התקבל טקסט קצר מדי ({len(segs)} קטעים) — הקובץ לא עודכן.')
            continue
        meta = {'source': f"Sefaria — {ref} ({(v.get('versionTitle') or '').strip()})", 'versionTitle': v.get('versionTitle'),
                'license': v.get('license'), 'versionSource': v.get('versionSource') or ''}
        save_if_changed(f'birkat-{key}.json', meta, segs, f'ברכת המזון — {label}')

# ---------------------------------------------------------------- Halacha
def shape_counts(title):
    d = http_json(f"{API}/shape/{urllib.parse.quote(title)}")
    node = next((x for x in d if isinstance(x, dict) and x.get('title') == title), d[0]) if isinstance(d, list) else d
    return [n if isinstance(n, int) else (len(n) if isinstance(n, list) else 0) for n in node.get('chapters', [])]

def topic_nodes(title):
    d = http_json(f"{API}/v2/raw/index/{urllib.parse.quote(title)}")
    return flatten_topics(((d.get('alt_structs') or {}).get('Topic') or {}).get('nodes') or [])

def flatten_topics(nodes):
    out = []
    def walk(lst):
        for n in lst:
            if n.get('nodes'): walk(n['nodes'])
            he = next((t.get('text') for t in n.get('titles', []) if t.get('lang') == 'he' and t.get('primary')), None) \
                 or next((t.get('text') for t in n.get('titles', []) if t.get('lang') == 'he'), None)
            if n.get('wholeRef') and he: out.append({'r': n['wholeRef'], 'he': he.strip()})
    walk(nodes)
    return out

def book_text_api(title, n):
    simanim, version, step = [], None, 25
    for a in range(1, n + 1, step):
        b = min(n, a + step - 1)
        v = texts_api(f'{title} {a}-{b}')
        chunk = v.get('text') or []
        if version is None: version = v
        elif v.get('versionTitle') != version.get('versionTitle'):
            raise RuntimeError(f'{title}: mixed versions in one book')
        if a == b: chunk = [chunk]
        if len(chunk) != b - a + 1:       # unexpected shape: fetch this range siman by siman
            chunk = [texts_api(f'{title} {k}').get('text') or [] for k in range(a, b + 1)]
        for s in chunk:
            simanim.append([clean(x) if isinstance(x, str) else '' for x in (s if isinstance(s, list) else [s])])
    return simanim, version

def update_halacha(manifest):
    books = manifest.setdefault('books', {})
    topics = manifest.setdefault('topics', {})
    for key, title, label in BOOKS:
        counts = shape_counts(title)
        text, v = book_text_api(title, len(counts))
        if sum(1 for s in text if any(s)) < len(text) * 0.8:
            problems.append(f'**{label}**: חסר טקסט בחלק גדול מהסימנים — הקובץ לא עודכן.')
            continue
        meta = {'source': f"Sefaria — {title} ({(v.get('versionTitle') or '').strip()})", 'title': title,
                'versionTitle': v.get('versionTitle'), 'license': v.get('license'), 'versionSource': v.get('versionSource') or ''}
        name = f'halacha-text-{key}.json'
        save_if_changed(name, meta, text, label)
        cur = read_json(name)
        entry = {'he': label, 'file': f'halacha-data-{key}.json', 'v': version_hash(cur['text']),
                 'counts': [len(s) for s in cur['text']], 'license': cur.get('license'), 'versionTitle': cur.get('versionTitle')}
        if books.get(title) != entry:
            if books.get(title) and books[title].get('counts') != entry['counts']:
                report.append(f"- **{label}**: מספר הסעיפים השתנה בחלק מהסימנים")
            books[title] = entry
        t = topic_nodes(title)
        if t and topics.get(title) != t:
            if topics.get(title): report.append(f'- **{label}**: רשימת הנושאים (הלכות …) עודכנה')
            topics[title] = t

def version_hash(text):
    return hashlib.sha1(dumps(text).encode('utf-8')).hexdigest()[:12]

def update_schedule():
    """One calendar request per day fills both schedule files. Returns True if either changed."""
    files = {'halacha-schedule.json': CALENDAR_ITEMS, 'src-schedule.json': OTHER_CALENDAR_ITEMS}
    old = {name: read_json(name) or {} for name in files}
    new = {name: {item: {k: v for k, v in (old[name].get(item) or {}).items()} for item in items} for name, items in files.items()}
    start, end = date.today() - timedelta(days=SCHEDULE_DAYS_BACK), date.today() + timedelta(days=SCHEDULE_DAYS_AHEAD)
    d = start
    while d <= end:
        k = d.isoformat()
        missing = any(k not in new[n][i] for n, items in files.items() for i in items)
        if missing or d >= date.today() - timedelta(days=1):      # refresh recent/future days too
            data = http_json(f"{API}/calendars?diaspora=0&year={d.year}&month={d.month}&day={d.day}")
            for name, items in files.items():
                for item in items:
                    it = next((i for i in data.get('calendar_items', []) if (i.get('title') or {}).get('en') == item), None)
                    if it and it.get('ref'):
                        new[name][item][k] = {'ref': it['ref'], 'he': (it.get('displayValue') or {}).get('he') or ''}
                        if (it.get('displayValue') or {}).get('en'): new[name][item][k]['en'] = it['displayValue']['en']
            time.sleep(0.5)
        d += timedelta(days=1)
    changed = False
    for name in files:
        for item in new[name]:
            new[name][item] = dict(sorted((k, v) for k, v in new[name][item].items() if k >= start.isoformat()))
        if new[name] != old[name]:
            write_json(name, new[name]); changed = True
    wrapper = "---\nlayout: null\npermalink: /data-schedule.json\n---\n{% include src-schedule.json %}"
    wp = os.path.join(ROOT, 'data-schedule.json')
    if not os.path.exists(wp) or open(wp, encoding='utf-8').read() != wrapper:
        with open(wp, 'w', encoding='utf-8') as f: f.write(wrapper)
        changed = True
    return changed

# ---------------------------------------------------------------- Hebcal (calendar, no times) + Baladi
HEBCAL = 'https://www.hebcal.com'
# The exact Hebcal requests the site makes that do not depend on the visitor's location — same
# parameters, kept here for a window of dates. The site looks them up by the same "signature".
HEBCAL_SETS = [
    'maj=on&mf=on&min=on&mod=on&nx=on',            # holiday line in the header
    'maj=on&min=on&mod=on&nx=on', 'i=on&maj=on&min=on&mod=on&nx=on',     # Birkat HaMazon additions
    'leyning=off&maj=on&s=on', 'i=on&leyning=off&maj=on&s=on',           # weekly portion, Shabbat Mevarchim, Bar Mitzvah
]
HEBCAL_DAYS_BACK, HEBCAL_DAYS_AHEAD = 35, 400

def wrapper(published, include):
    s = f"---\nlayout: null\npermalink: /{published}\n---\n{{% include {include} %}}"
    p = os.path.join(ROOT, published)
    if os.path.exists(p) and open(p, encoding='utf-8').read() == s: return False
    with open(p, 'w', encoding='utf-8') as f: f.write(s)
    return True

def write_if_changed(name, obj):
    s = dumps(obj)
    p = os.path.join(INC, name)
    if os.path.exists(p) and open(p, encoding='utf-8').read() == s: return False
    with open(p, 'w', encoding='utf-8') as f: f.write(s)
    return True

def update_hebcal():
    """Hebcal's calendar (holidays, Rosh Chodesh, fasts, weekly portion, haftara) — committed directly."""
    start, end = date.today() - timedelta(days=HEBCAL_DAYS_BACK), date.today() + timedelta(days=HEBCAL_DAYS_AHEAD)
    sets = {}
    for sig in HEBCAL_SETS:
        d = http_json(f"{HEBCAL}/hebcal?cfg=json&v=1&{sig}&start={start.isoformat()}&end={end.isoformat()}")
        items = d.get('items') or []
        if not items: raise RuntimeError('Hebcal returned nothing for ' + sig)
        sets[sig] = {'start': start.isoformat(), 'end': end.isoformat(), 'items': items}
        time.sleep(0.5)
    leyning = {}
    d = start + timedelta(days=(5 - start.weekday()) % 7)          # first Saturday
    while d <= end:
        for il in (False, True):
            try:
                r = http_json(f"{HEBCAL}/leyning?cfg=json&triennial=off&date={d.isoformat()}" + ('&i=on' if il else ''))
                leyning[d.isoformat() + ('|il' if il else '')] = r
            except Exception as e:
                problems.append(f'**Hebcal — קריאת התורה ל־{d.isoformat()}**: {e}')
            time.sleep(0.3)
        d += timedelta(days=7)
    note = 'נוצר אוטומטית מ־Hebcal.com (CC BY 4.0) — לא לערוך ידנית'
    changed = write_if_changed('src-hebcal.json', {'note': note, 'sets': sets})
    changed |= write_if_changed('src-leyning.json', {'note': note, 'start': start.isoformat(), 'end': end.isoformat(), 'days': leyning})
    changed |= wrapper('data-hebcal.json', 'src-hebcal.json')
    changed |= wrapper('data-leyning.json', 'src-leyning.json')
    return changed

def update_parasha():
    """The weekly portion for the line under the header of every page — Israel and abroad, per date —
    from the files above (Sefaria's schedule; Hebcal's readings for Israel / abroad, to see where they differ).
    _includes/src-parasha.json + data-parasha.json: {"days": {"2026-10-25": ["וירא"] or ["IL", "abroad"]}}"""
    sched = (read_json('src-schedule.json') or {}).get('Parashat Hashavua') or {}
    ley = (read_json('src-leyning.json') or {}).get('days') or {}
    def names(k):
        out = []
        for it in (ley.get(k) or {}).get('items') or []:
            he = re.sub('[\u0591-\u05c7]', '', ((it.get('name') or {}).get('he') or '')).replace('\u05be', '-')
            he = re.sub(r'\s*\(בשבת\)', '', he).strip()
            if he and not he.startswith('ערב '): out.append(he)
        return ' / '.join(out)
    days = {}
    for k, v in sorted(sched.items()):
        d = date.fromisoformat(k)
        sat = (d + timedelta(days=(5 - d.weekday()) % 7)).isoformat()
        il, ab = names(sat + '|il'), names(sat)
        here = (v.get('he') or '').strip()
        if not here: continue
        if il == 'שמחת תורה' and ab.startswith('שמיני עצרת'): il = 'שמיני עצרת ושמחת תורה'   # one day in Israel
        days[k] = [il, ab] if (il and ab and il != ab) else [here]
    changed = write_if_changed('src-parasha.json', {'note': 'נוצר אוטומטית — לא לערוך ידנית', 'days': days})
    changed |= wrapper('data-parasha.json', 'src-parasha.json')
    return changed

BALADI_PAGE = 'ברכת המזון/בלדי 2'
def update_baladi():
    """Birkat HaMazon, Yemenite (Baladi) nusach, from Hebrew Wikisource (CC BY-SA) — goes through the pull request."""
    url = ('https://he.wikisource.org/w/api.php?action=parse&page=' + urllib.parse.quote(BALADI_PAGE)
           + '&prop=text|revid&disableeditsection=1&format=json')
    d = http_json(url)
    html = (((d.get('parse') or {}).get('text') or {}).get('*')) or ''
    html = re.sub(r'<!--.*?-->', '', html, flags=re.S).strip()   # Wikipedia's server notes change on every request
    html = safe_html(html)
    if len(html) < 2000:
        problems.append('**ברכת המזון — תימן (בלדי)**: התקבל טקסט קצר מדי מוויקיטקסט — הקובץ לא עודכן.')
        return
    old = read_json('src-baladi.json')
    if old and old.get('html') == html: wrapper('data-baladi.json', 'src-baladi.json'); return
    report.append('- **ברכת המזון — תימן (בלדי)** (`_includes/src-baladi.json`): ' + ('הנוסח בוויקיטקסט עודכן' if old else 'נוסף לאתר'))
    write_if_changed('src-baladi.json', {'source': 'ויקיטקסט — ' + BALADI_PAGE, 'license': 'CC-BY-SA',
                                         'revid': (d.get('parse') or {}).get('revid'), 'downloaded': TODAY, 'html': html})
    wrapper('data-baladi.json', 'src-baladi.json')

# ---------------------------------------------------------------- main
def main():
    os.chdir(ROOT)
    schedule_only = '--schedule-only' in sys.argv
    if schedule_only:
        try:
            print('schedule changed' if update_schedule() else 'schedule unchanged')
        except Exception as e:
            print('Schedule update failed:', e)     # the site keeps the previous schedule (it covers 4 months ahead)
        try:
            print('hebcal changed' if update_hebcal() else 'hebcal unchanged')
        except Exception as e:
            print('Hebcal update failed:', e)       # the site keeps using the previous file / Hebcal itself
        try:
            print('parasha changed' if update_parasha() else 'parasha unchanged')
        except Exception as e:
            print('Parasha update failed:', e)
        try:
            import hebcal_zmanim                     # sunrise/sunset and Shabbat times for the TV cities, 180 days
            print('zmanim changed' if hebcal_zmanim.update(sys.modules[__name__]) else 'zmanim unchanged')
        except Exception as e:
            print('Hebcal zmanim update failed:', e)   # the site keeps the previous files / asks Hebcal itself
        return
    update_tehillim()
    update_birkat()
    try:
        update_baladi()
    except Exception as e:
        problems.append(f'**ברכת המזון — תימן (בלדי)**: לא ניתן היה להוריד מוויקיטקסט ({e}).')
    try:                                     # the Yemenite siddur, from Wikisource (siddur_baladi.py)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import siddur_baladi
        siddur_baladi.update(sys.modules[__name__])
    except Exception as e:
        problems.append(f'**סידור נוסח תימן**: העדכון נכשל ({e}).')
    try:                                     # local copies of the Sefaria siddurim (siddur_sefaria.py)
        import siddur_sefaria
        siddur_sefaria.update(sys.modules[__name__])
    except Exception as e:
        problems.append(f'**סידורים מספריא**: העדכון נכשל ({e}).')
    manifest = read_json('halacha-manifest.json') or {}
    before = json.dumps(manifest, sort_keys=True, ensure_ascii=False)
    update_halacha(manifest)
    if json.dumps(manifest, sort_keys=True, ensure_ascii=False) != before:
        manifest['updated'] = TODAY
        write_json('halacha-manifest.json', manifest)
    # Arukh HaShulchan, Mishnah, Rambam, Tanakh … (update_library.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from update_library import Library
    Library(sys.modules[__name__]).run()
    out = os.environ.get('REPORT_FILE', 'update-report.md')
    with open(out, 'w', encoding='utf-8') as f:
        if problems: f.write('### ⚠️ דורש בדיקה\n' + '\n'.join('- ' + p for p in problems) + '\n\n')
        f.write('### מה השתנה\n' + ('\n'.join(report) if report else 'לא נמצאו שינויים בטקסטים.') + '\n')
    print(open(out, encoding='utf-8').read())

if __name__ == '__main__':
    main()
