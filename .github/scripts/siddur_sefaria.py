#!/usr/bin/env python3
"""
Local copies of the siddurim the site takes from Sefaria — only where Sefaria's Hebrew edition has a
licence that also allows a site with ads (Public Domain / CC0 / CC-BY / CC-BY-SA). Otherwise the
page keeps loading that siddur from Sefaria, as before.

  _includes/src-siddur-<key>.json        the table of contents: [{r: Sefaria ref, p: path, h: Hebrew, c: chunk}]
  _includes/src-siddur-<key>-<n>.json    the texts: {texts: {ref: [segment html, …]}}
  data-siddur-<key>*.json                 published copies (Jekyll wrappers)

Exactly the same requests the page itself makes (siddur.js: sdLoadLeaves / sdFetchLeaf), so the page
reads the same text, just from the site. Used by update_sources.py once a week (goes through the PR).
"""
import json, os, re, time, urllib.parse

BOOKS = [   # key (as in siddur.js), Sefaria title, Hebrew name, options
    # Sefaria's main edition (Torat Emet) is CC-BY-NC since 12/2026: the Metsudah siddur (CC-BY) where it has the
    # piece, otherwise the same piece from free sources (SEFARD_SUBS); the rest (not shown by the site) is left out
    ('sefard', 'Siddur Sefard', 'סידור נוסח ספרד', {'prefer': ['The Metsudah siddur, 1981'], 'omit_unfree': True,
        'omit': ['Siddur Sefard, Upon Arising, Introductory Prayers'],   # on Wikisource only without vowel points
        'substitute': 'SEFARD_SUBS'}),
    ('edot', 'Siddur Edot HaMizrach', 'סידור עדות המזרח', {}),
    # Sefaria's main Hebrew edition (Torat Emet) has no stated licence: the Metsudah siddur (CC-BY) instead
    ('ashkenaz', 'Siddur Ashkenaz', 'סידור נוסח אשכנז', {'prefer': [
        'The Metsudah siddur, 1981',
        'The Metsudah siddur: a new linear siddur with English translation by Avrohom Davis, 1981',
        'Daat Siddur Ashkenaz'],
        # pieces whose only edition has no stated licence — the same words from a free source
        'substitute': {
            # Sefaria's piece is the "Tanach with Nikkud" text of Exodus 20:2-14 (no licence on the siddur copy;
            # the Tanakh edition itself is Public Domain), split into the ten commandments
            'Siddur Ashkenaz, Weekday, Shacharit, Post Service, Ten Commandments':
                {'from': 'Exodus 20:2-14', 'version': 'Tanach with Nikkud', 'make': lambda v: ten_commandments(v)},
            # Sefaria's only editions of these two have no free licence (Siddur Veshinantam: none stated;
            # Torat Emet: CC-BY-NC since 12/2026) — the same sections of Siddur Ashkenaz on Hebrew Wikisource (CC-BY-SA)
            "Siddur Ashkenaz, Weekday, Maariv, Additions for Motza'ei Shabbat, Veyiten Lekha":
                {'parts': [('ws', 'סידור/נוסח אשכנז/שבת/ערבית למוצאי שבת', 'ויתן_לך', {'deep': False})]},
            'Siddur Ashkenaz, Shabbat, Kabbalat Shabbat, Bameh Madlikin':
                {'parts': [('ws', 'סידור/נוסח אשכנז/שבת/קבלת שבת', 'במה_מדליקין', {'deep': False})]},
        }}),
    # Sefaria's edition is the Hebrew Wikisource text (סידור תורה אור) — Wikisource is CC-BY-SA
    ('chabad', 'Weekday Siddur Chabad', 'סידור נוסח חב״ד', {'licenses': {'Wikisource': 'CC-BY-SA'}}),
]
# ---------------------------------------------------------------- Siddur Sefard: free sources for the pieces
# whose only Sefaria edition is Torat Emet (CC-BY-NC). WS = Siddur Nusach Sefard on Hebrew Wikisource.
WS_SEF = 'סידור/נוסח ספרד/'
WS_ALL = WS_SEF + 'תפילות כל השנה'          # the whole weekday/festival order on one page
WS_WEEK = WS_SEF + 'חול/שחרית'
CHABAD = {'licenses': {'Wikisource': 'CC-BY-SA'}}   # Siddur Torah Or (Wikisource) via Sefaria, as the Chabad siddur
KETER_FROM = r'^\s*כשהש.ץ חוזר'                      # the Kedusha "Keter" of Musaf: identical in Nusach Ari
NO_YAALEH = (r'יעלה ויב', r'^\s*ותחזינה')            # Musaf: no Ya'aleh VeYavo
# the day labels of Wikisource's festival Musaf, in the words siddur.js understands (sdClassify)
REGALIM_LABELS = [
    (r'<small>ביו"ט ראשון \(ושני\) של פסח:</small>', '<small>ביום טוב ראשון של פסח:</small>'),
    (r'<small>בשאר ימי פסח:</small>', '<small>בחול המועד פסח ובשביעי של פסח:</small>'),
    (r'<small>ביו"ט של סוכות:</small>', '<small>ביום טוב של סוכות:</small>'),
    (r'<small>בט"ז בתשרי \(בא"י\):</small>', '<small>ליום א׳ דחול המועד סוכות:</small>'),
    (r'<small>בי"ז בתשרי:</small>', '<small>ליום ב׳ דחול המועד סוכות:</small>'),
    (r'<small>בי"ח בתשרי:</small>', '<small>ליום ג׳ דחול המועד סוכות:</small>'),
    (r'<small>בי"ט בתשרי:</small>', '<small>ליום ד׳ דחול המועד סוכות:</small>'),
    (r"<small>בכ' בתשרי:</small>", '<small>ליום ה׳ דחול המועד סוכות:</small>'),
    (r'<small>בהושענא רבה:</small>', '<small>להושענא רבה (חול המועד סוכות):</small>'),
]
def _amidah_frame(middle, keter_leaf):
    """A Musaf Amidah: the weekday blessings of Nusach Sefard around a middle blessing; the Kedusha
    "Keter" (said only in the repetition) from the Chabad siddur, where Wikisource's Sefard pages lack it."""
    return [
        ('label', '<small>כִּי שֵׁם יְהֹוָה אֶקְרָא הָבוּ גֹדֶל לֵאלֹהֵינוּ</small>'),
        ('ws', WS_ALL, 'אבות', {'drop': r'^\s*במנחה'}),
        ('ws', WS_ALL, 'גבורות'),
        ('leaf', keter_leaf, 'Wikisource', dict(CHABAD, **{'from': KETER_FROM, 'to': r'^\s*אתה קדוש'})),
        ('ws', WS_ALL, 'קדושת_השם', {'from': r'^\s*אתה קדוש'}),
    ] + middle + [
        ('ws', WS_ALL, 'עבודה', {'skip': NO_YAALEH}),
        ('ws', WS_ALL, 'הודאה'),
        ('ws', WS_ALL, 'ברכת_כהנים'),
        ('ws', WS_ALL, 'שלום'),
        ('ws', WS_ALL, 'אלוהי_נצור'),
    ]

SEFARD_SUBS = {
    'Siddur Sefard, Additional Prayers , Supplications After Prayers':
        {'parts': [('ws', WS_SEF + 'הוספות לאחר התפילה', 'תפילה_לאחר_התפילה')]},
    'Siddur Sefard, Additional Prayers , Chapter of Song':
        {'parts': [('label', '<small>הקדמה</small>'), ('ws', 'פרק שירה הקדמה', None)]
                + [x for t in 'אבגדהו' for x in (('label', f'<small>פרק {t}</small>'), ('ws', 'פרק שירה ' + t, None, {'drop': r'^\s*ראו גם|בקשה לאחר קריאת'}))]},
    'Siddur Sefard, Weekday Mincha, Torah Reading for Fast Day':
        {'parts': [('label', '<small>בתענית ציבור מוציאים ספר תורה וקוראים "ויחל" (שמות לב, יא–יד; לד, א–י):</small>'),
                   ('tanakh', 'Exodus 32:11-14'), ('tanakh', 'Exodus 34:1-10'),
                   ('label', '<small>ומפטירים "דרשו" (ישעיהו נה, ו – נו, ח):</small>'),
                   ('tanakh', 'Isaiah 55:6-56:8')]},
    'Siddur Sefard, Kiddush Levanah':
        {'parts': [('ws', WS_SEF + 'קידוש לבנה', None)]},
    'Siddur Sefard, Shaking Lulav':
        {'parts': [('leaf', 'Weekday Siddur Chabad, Lulav', 'Wikisource', CHABAD)]},
    'Siddur Sefard, Rosh Chodesh, Hallel':
        {'parts': [('ws', WS_SEF + 'שחרית לחג השבועות', 'הלל_שלם')]},
    'Siddur Sefard, Rosh Chodesh, Song of the Day':
        {'parts': [('leaf', 'Siddur Sefard, Weekday Shacharit, Song of the Day', 'The Metsudah siddur, 1981')]},
    'Siddur Sefard, Rosh Chodesh, Barchi Nafshi':
        {'parts': [('leaf', 'Siddur Sefard, Weekday Shacharit, Barchi Nafshi', 'The Metsudah siddur, 1981')]},
    'Siddur Sefard, Rosh Chodesh, Torah Reading':
        {'parts': [('leaf', 'Siddur Sefard, Weekday Shacharit, Torah Reading', 'The Metsudah siddur, 1981',
                    {'from': r'^\s*כשפותחין', 'to': r'^\s*בעת הגבהת'}),
                   ('label', '<small>קריאה לראש חודש (במדבר כח, א–טו) — ארבעה עולים:</small>'),
                   ('tanakh', 'Numbers 28:1-15'),
                   ('leaf', 'Siddur Sefard, Weekday Shacharit, Torah Reading', 'The Metsudah siddur, 1981',
                    {'from': r'^\s*בעת הגבהת', 'to': r'^\s*בשני וחמישי'})]},
    "Siddur Sefard, Rosh Chodesh, Ashrei Uva L'Tziyon":
        {'parts': [('ws', WS_WEEK, 'אשרי_2'), ('ws', WS_WEEK, 'קדושה_דסידרא')]},
    'Siddur Sefard, Rosh Chodesh, Returning Sefer Torah':
        {'parts': [('ws', WS_WEEK, 'הכנסת_ספר_התורה', {'from': r'יהללו את שם', 'to': r'מזמור לדוד'}),
                   ('ws', WS_WEEK, 'הכנסת_ספר_התורה', {'from': r'לדוד מזמור', 'sub': [(r'^<small>בחול:</small>(<br>)?', '')]})]},
    'Siddur Sefard, Rosh Chodesh, Mussaf':
        {'parts': _amidah_frame([('ws', WS_ALL, 'מוסף_ראש_חודש')], 'Weekday Siddur Chabad, Rosh Chodesh')},
    'Siddur Sefard, Holidays, Yom Tov Musaf Amidah':
        # shown on Chol HaMoed only (siddur.js): the Yom Tov days' verses are left out
        {'parts': _amidah_frame([('ws', WS_ALL, 'מוסף_של_שלוש_רגלים', {'split': True, 'sub': REGALIM_LABELS,
                                   'drop': r'^\s*(ביום טוב|בשבועות|בשמיני עצרת|בחול המועד סוכות \(בחו)'})],
                                'Weekday Siddur Chabad, Musaf for Festivals')},
    # no free Sefard text of the hoshanot: Ashkenaz (Eastern) on Wikisource — the same piyyutim, a slightly longer order
    'Siddur Sefard, Sukkot, Order of Hoshanot':
        {'parts': [('label', '<small>ההושענות לפי נוסח אשכנז מוויקיטקסט — בנוסח ספרד יש שינויים קלים.</small>')]},
    'Siddur Sefard, Sukkot, First Day & Chol HaMoed':
        {'parts': [x for a, name in (('ליום_ראשון_של_סוכות', 'למען אמתך'), ('ליום_שני_של_סוכות', 'אבן שתיה'),
                                     ('ליום_שלישי_של_סוכות', 'אערוך שועי'), ('ליום_רביעי_של_סוכות', 'אום אני חומה'),
                                     ('ליום_חמישי_של_סוכות', 'אל למושעות'), ('ליום_שישי_של_סוכות', 'אדון המושיע'),
                                     ('הושענות_לשבת', 'אום נצורה'), ('כל_יום', 'בכל יום'))
                   for x in (('label', f'<small>{name}</small>'), ('ws', 'הושענות/נוסח אשכנז (מזרחי)', a))]},
    'Siddur Sefard, Sukkot, Hoshana Rabba':
        {'parts': [('ws', 'הושענות/נוסח אשכנז (מזרחי)', 'הושענות_להושענא_רבה')]},
    "Siddur Sefard, Fast Days, Selichot for Asara B'Tevet":
        {'parts': [('ws', WS_SEF + 'סליחות לעשרה בטבת', None)]},
    'Siddur Sefard, Fast Days, Selichot for Taanit Esther':
        {'parts': [('ws', WS_SEF + 'סליחות לתענית אסתר', None)]},
    'Siddur Sefard, Fast Days, Selichot for 17 Tamuz':
        {'parts': [('ws', WS_SEF + 'סליחות לשבעה עשר בתמוז', None)]},
}

OK_LICENSES = ('public domain', 'cc0', 'cc-by', 'cc-by-sa')
CHUNK_BYTES = 1_100_000

def license_ok(lic):
    l = (lic or '').strip().lower()
    return l in OK_LICENSES or l.startswith('cc-by-sa') or (l.startswith('cc-by') and 'nc' not in l and 'nd' not in l)

def leaves_of(U, book):
    """The pieces of the book, in order — as sdLoadLeaves in siddur.js."""
    out = []
    try:
        data = U.http_json('https://www.sefaria.org/api/shape/' + urllib.parse.quote(book))
        def walk(node):
            if isinstance(node, list):
                for x in node: walk(x)
                return
            if not isinstance(node, dict): return
            ch = node.get('chapters')
            nested = isinstance(ch, list) and any(isinstance(x, dict) for x in ch)
            if isinstance(node.get('title'), str) and node['title'] != book and not nested:
                out.append({'r': node['title'], 'h': node.get('heTitle') or ''}); return
            if nested: walk(ch)
        walk(data)
    except Exception:
        out = []
    if not out:
        data = U.http_json('https://www.sefaria.org/api/v2/raw/index/' + urllib.parse.quote(book))
        def title(node, lang):
            t = [x for x in node.get('titles') or [] if x.get('lang') == lang]
            p = next((x for x in t if x.get('primary')), t[0] if t else None)
            return p['text'] if p else (node.get('key', '') if lang == 'en' else '')
        def walk(node, en, he):
            dflt = node.get('default') or node.get('key') == 'default'
            my_en = en if dflt else (en + ', ' if en else '') + title(node, 'en')
            my_he = he if dflt else (he + ', ' if he else '') + title(node, 'he')
            if node.get('nodes'):
                for n in node['nodes']: walk(n, my_en, my_he)
            else:
                out.append({'r': book + ', ' + my_en, 'h': my_he})
        walk(data.get('schema') or {}, '', '')
    pre = book + ', '
    for l in out: l['p'] = l['r'][len(pre):] if l['r'].startswith(pre) else l['r']
    return out

def flatten(t, out=None):
    out = [] if out is None else out
    if isinstance(t, list):
        for x in t: flatten(x, out)
    elif t is not None and t != '':
        out.append(str(t))
    return out

def U_retry(e, a):
    from update_sources import retry_wait
    return retry_wait(e, a)

def get_json(url, tries=6):
    import urllib.request, urllib.error
    for a in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'limood.org.il source updater (https://limood.org.il)'})
            with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if a == tries - 1: raise
            time.sleep(min(U_retry(e, a), 300)); continue
        except Exception as e:
            if a == tries - 1: raise
        time.sleep(3 + a * 5)

def ten_commandments(verses):
    """Exodus 20:2-14 (13 verses) -> the ten commandments, as in the siddur."""
    v = [re.sub(r'(נ[ָּ]+י)ַ(?=[\s׃]|$)', r'\1', x) for x in verses]   # פָּנָיַ: a vowel of the other cantillation reading
    if len(v) != 13: return []
    short = [x.strip() + ('׃' if not x.strip().endswith('׃') else '') for x in v[11].split('׃') if x.strip()]
    return [v[0], ' '.join(v[1:5]), v[5], ' '.join(v[6:10]), v[10]] + short + [v[12]]

# ---------------------------------------------------------------- pieces made of other free texts
# A substitute is a list of parts, each giving segments:
#   ('ws', page, anchor, opts)   a section of a Hebrew Wikisource page (siddur_wikisource.py; anchor None = whole page)
#   ('leaf', ref, version, opts) a piece of a Sefaria text in a given (free) edition
#   ('tanakh', ref, opts)        verses from Sefaria's "Tanach with Nikkud" (Public Domain), one segment per verse
#   ('label', html)              a short heading / instruction line of the site's own
# opts: from / to (regex on the plain text: start at the first segment that matches, stop before the
# first that matches after it), drop (regex: leave those segments out), licenses (as in BOOKS).
def _plain(h):
    return re.sub(r'[֑-ׇ]', '', re.sub(r'<[^>]+>', ' ', h or ''))

def _cut(segs, o):
    if o.get('split'):                             # one line per segment (so each line keeps its own condition)
        segs = [y for x in segs for y in re.split(r'<br\s*/?>', x) if y.strip()]
    for pat, rep in o.get('sub') or ():            # (regex, replacement) on the HTML
        segs = [re.sub(pat, rep, x) for x in segs]
    if o.get('from'):
        i = next((k for k, x in enumerate(segs) if re.search(o['from'], _plain(x))), None)
        segs = segs[i:] if i is not None else []
    if o.get('to') and segs:
        j = next((k for k, x in enumerate(segs) if k > 0 and re.search(o['to'], _plain(x))), None)
        if j is not None: segs = segs[:j]
    if o.get('drop'): segs = [x for x in segs if not re.search(o['drop'], _plain(x))]
    if o.get('skip') and segs:                  # (from, to): leave out a run in the middle
        a = next((k for k, x in enumerate(segs) if re.search(o['skip'][0], _plain(x))), None)
        if a is not None:
            b = next((k for k, x in enumerate(segs) if k > a and re.search(o['skip'][1], _plain(x))), len(segs))
            segs = segs[:a] + segs[b:]
    return segs

def compose(U, parts):
    """-> (segments, [(source, licence)]) or (None, why) when a part is missing or not free."""
    import siddur_wikisource as W
    out, src = [], []
    for part in parts:
        kind = part[0]
        if kind == 'label':
            out.append(part[1]); continue
        if kind == 'ws':
            _, page, anchor, o = (part + ({},))[:4]
            segs = W.piece(U, page, anchor, o.get('deep', True), o.get('until'))
            book_ = re.sub(r' (הקדמה|[א-ת])$', '', '/'.join(page.split('/')[:2]))   # 'סידור/נוסח ספרד', 'פרק שירה'
            m = {'versionTitle': 'ויקיטקסט — ' + book_, 'license': 'CC-BY-SA'}
        elif kind == 'leaf':
            _, ref, version, o = (part + ({},))[:4]
            segs, m = leaf_text(U, ref, {'licenses': o.get('licenses') or {}}, version)
        elif kind == 'tanakh':
            _, ref, o = (part + ({},))[:3]
            segs, m = leaf_text(U, ref, {}, 'Tanach with Nikkud')
            if m and not m.get('license'): m['license'] = 'Public Domain'
        else:
            raise ValueError(kind)
        segs = _cut(segs or [], o)
        if not m or not segs: return None, f'{kind} {part[1]}: no text'
        if not license_ok(m['license']): return None, f'{kind} {part[1]}: licence {m["license"]}'
        out += segs
        if (m['versionTitle'], m['license']) not in src: src.append((m['versionTitle'], m['license']))
    return out, src

def leaf_text(U, ref, opts=None, version=None):
    opts = opts or {}
    sub = (opts.get('substitute') or {}).get(ref)
    if sub and version is None and 'parts' in sub:
        segs, src = compose(U, sub['parts'])
        if segs and not src: src = [('לימוד יומי', 'Public Domain')]    # only the site's own lines
        if segs:
            lic = 'CC-BY-SA' if any(l == 'CC-BY-SA' for _, l in src) else ('CC-BY' if any(l.startswith('CC-BY') for _, l in src) else 'Public Domain')
            return segs, {'versionTitle': ' + '.join(t for t, _ in src), 'license': lic}
        print('substitute failed:', ref, src)
    if sub and version is None and 'from' in sub:
        segs, m = leaf_text(U, sub['from'], {}, sub.get('version'))
        if m and segs and license_ok(m['license']):
            segs = sub['make'](segs)
            if segs: return segs, {'versionTitle': f"{m['versionTitle']} ({sub['from']})", 'license': m['license']}
    q = 'hebrew' if version is None else 'hebrew|' + version
    d = get_json('https://www.sefaria.org/api/v3/texts/' + urllib.parse.quote(ref) + '?version=' + urllib.parse.quote(q)) or {}
    v = (d.get('versions') or [None])[0]
    time.sleep(0.25)
    segs = [U.safe_html(x) for x in flatten(v.get('text'))] if v else []   # stored HTML: allowlist only
    m = {'versionTitle': v.get('versionTitle'), 'license': v.get('license')} if v else None
    if m and m['versionTitle'] in (opts.get('licenses') or {}): m['license'] = opts['licenses'][m['versionTitle']]
    if version is None and (not m or not segs or not license_ok(m['license'])):
        for alt in opts.get('prefer') or []:          # a free edition of the same piece
            s2, m2 = leaf_text(U, ref, opts, alt)
            if m2 and s2 and license_ok(m2['license']): return s2, m2
    if not m: return None, None
    return segs, m

def update_book(U, key, book, he, opts=None):
    leaves = leaves_of(U, book)
    if not leaves: raise RuntimeError('no table of contents')
    texts, meta, remote = {}, None, []
    omitted = []
    for i, l in enumerate(leaves):
        if l['r'] in (opts.get('omit') or ()):
            l['omit'] = True; omitted.append(l['r']); continue
        segs, m = leaf_text(U, l['r'], opts)
        if m is None or (not segs and not license_ok(m['license'])): continue   # a heading with no text of its own
        if not license_ok(m['license']) and opts.get('omit_unfree'):
            l['omit'] = True; omitted.append(l['r']); continue                  # not shown by the site: left out
        if not license_ok(m['license']):
            remote.append({'r': l['r'], 'v': m['versionTitle']})    # no free edition: the page reads it from Sefaria
            if len(remote) > max(3, len(leaves) // 10):
                return f'נשאר בטעינה מספריא — המהדורה "{m["versionTitle"]}" ברישיון {m["license"] or "לא ידוע"}'
            continue
        if meta is None: meta = m
        elif m['versionTitle'] != meta['versionTitle']:
            meta.setdefault('others', set()).add(m['versionTitle'])
        if segs: texts[l['r']] = segs
    if not texts: raise RuntimeError('no text')
    leaves = [l for l in leaves if not l.get('omit')]
    # chunks of ~1MB, in book order
    chunks, cur, size = [], {}, 0
    for l in leaves:
        if l['r'] not in texts: continue
        b = len(json.dumps(texts[l['r']], ensure_ascii=False).encode())
        if cur and size + b > CHUNK_BYTES: chunks.append(cur); cur, size = {}, 0
        cur[l['r']] = texts[l['r']]; size += b
        l['c'] = len(chunks)
    if cur: chunks.append(cur)
    index = {'book': book, 'versionTitle': meta['versionTitle'], 'license': meta['license'],
             'alsoVersions': sorted(meta.get('others') or []),      # pieces from another (free) edition
             'note': 'נוצר אוטומטית מספריא — לא לערוך ידנית',
             'remote': remote,        # pieces with no free edition — still read from Sefaria by the page
             'omitted': len(omitted), # pieces with no free edition that the site does not show — left out
             'leaves': [{k: l[k] for k in ('r', 'p', 'h', 'c') if k in l} for l in leaves]}
    old = U.read_json(f'src-siddur-{key}.json')
    old_texts = {}
    if old:
        for n in range(1 + max([x.get('c', 0) for x in old.get('leaves', [])] or [0])):
            o = U.read_json(f'src-siddur-{key}-{n}.json')
            if o: old_texts.update(o.get('texts') or {})
    changed = [r for r in set(texts) | set(old_texts) if texts.get(r) != old_texts.get(r)]
    same_index = old and {k: v for k, v in old.items() if k != 'downloaded'} == index
    if same_index and not changed:
        for n in range(len(chunks)): U.wrapper(f'data-siddur-{key}-{n}.json', f'src-siddur-{key}-{n}.json')
        U.wrapper(f'data-siddur-{key}.json', f'src-siddur-{key}.json')
        return None
    index['downloaded'] = U.TODAY
    U.write_if_changed(f'src-siddur-{key}.json', index)
    U.wrapper(f'data-siddur-{key}.json', f'src-siddur-{key}.json')
    for n, ch in enumerate(chunks):
        U.write_if_changed(f'src-siddur-{key}-{n}.json', {'book': book, 'versionTitle': meta['versionTitle'], 'texts': ch})
        U.wrapper(f'data-siddur-{key}-{n}.json', f'src-siddur-{key}-{n}.json')
    # leftovers from a longer earlier version
    for f in os.listdir(U.INC):
        m = re.fullmatch(rf'src-siddur-{key}-(\d+)\.json', f)
        if m and int(m.group(1)) >= len(chunks):
            os.remove(os.path.join(U.INC, f))
            w = os.path.join(U.ROOT, f'data-siddur-{key}-{m.group(1)}.json')
            if os.path.exists(w): os.remove(w)
    line = f'- **{he}** (`_includes/src-siddur-{key}*.json`): ' + (f'{len(changed)} קטעים השתנו' if old else f'נוסף לאתר ({len(texts)} קטעים, {len(chunks)} קבצים)')
    if remote and (not old or [x['r'] for x in old.get('remote') or []] != [x['r'] for x in remote]):
        line += f'\n  - {len(remote)} קטעים בלי מהדורה חופשית נשארים בטעינה מספריא: ' + ', '.join(x['r'].split(', ', 1)[-1] for x in remote)
    if old and changed:
        line += '\n  - לדוגמה: ' + ', '.join(sorted(changed)[:6])
    if omitted and (not old or old.get('omitted') != len(omitted)):
        line += f'\n  - {len(omitted)} קטעים בלי מהדורה חופשית הושמטו (אינם מוצגים בדף הסידור)'
    U.report.append(line)
    return None

def update(U):
    for key, book, he, opts in BOOKS:
        if opts.get('substitute') == 'SEFARD_SUBS': opts = dict(opts, substitute=SEFARD_SUBS)
        try:
            skipped = update_book(U, key, book, he, opts)
            if skipped:
                print(he, skipped)
                if U.read_json(f'src-siddur-{key}.json'):
                    U.problems.append(f'**{he}**: {skipped}. העותק שבאתר לא עודכן — כדאי להחליט אם להסיר אותו.')
        except Exception as e:
            U.problems.append(f'**{he}**: העדכון מספריא נכשל ({e}) — האתר ממשיך עם הקבצים הקיימים / ספריא.')
