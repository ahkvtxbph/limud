#!/usr/bin/env python3
"""Puts the TV board's files inside the app (app/src/main/assets/site/), rendered from this repository
the way Jekyll renders them for the site — so the app works without internet from its very first start.
When online, the app replaces this copy with the site's newer files (/tv/app-files.json lists them).
Usage (from _android/): python3 tools/bundle_site.py [build-number]"""
import json, os, re, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
OUT = os.path.join(HERE, '..', 'app', 'src', 'main', 'assets', 'site')
BUILD = sys.argv[1] if len(sys.argv) > 1 else str(int(time.time()))


def site_files():
    """The same list as tv/app-files.json, from the repository."""
    files = ['/tv/', '/tv/common.js', '/tv/qrcode.js', '/shared.js', '/siddur.js', '/icon-192.png', '/tv/fonts/frank-ruhl-libre-hebrew-500-normal.woff2', '/tv/fonts/frank-ruhl-libre-latin-500-normal.woff2', '/tv/fonts/frank-ruhl-libre-hebrew-700-normal.woff2', '/tv/fonts/frank-ruhl-libre-latin-700-normal.woff2', '/tv/fonts/frank-ruhl-libre-hebrew-900-normal.woff2', '/tv/fonts/frank-ruhl-libre-latin-900-normal.woff2',
             '/data-parasha.json',
             '/data-hebcal.json', '/data-leyning.json', '/data-zmanim.json']
    zm = sorted((f for f in os.listdir(REPO) if re.fullmatch(r'data-zmanim-\d+\.json', f)),
                key=lambda f: int(re.findall(r'\d+', f)[0]))
    return files + ['/' + f for f in zm]


def source(path):
    """The repository file behind a site path."""
    rel = path.lstrip('/')
    if rel.endswith('/') or rel == '':
        rel += 'index.html'
    return os.path.join(REPO, rel), rel


def render(text):
    """What Jekyll does to these files: drops the front matter, fills site.time and the includes."""
    m = re.match(r'---\n.*?\n---\n?', text, re.S)
    if not m:
        return text
    body = text[m.end():]
    body = re.sub(r"\{\{\s*site\.time\s*\|\s*date:\s*'%s'\s*\}\}", BUILD, body)
    body = re.sub(r'\{%\s*include\s+([\w./-]+)\s*%\}',
                  lambda i: open(os.path.join(REPO, '_includes', i.group(1)), encoding='utf-8').read(), body)
    left = re.search(r'\{\{|\{%', body)
    if left:
        raise SystemExit('Liquid left unrendered near: ' + body[left.start():left.start() + 80])
    return body


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    total = 0
    for path in site_files():
        src, rel = source(path)
        dst = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if rel.endswith(('.png', '.jpg', '.ico', '.woff2')):
            shutil.copyfile(src, dst)
        else:
            with open(src, encoding='utf-8') as f:
                out = render(f.read())
            if rel.endswith('.json'):
                json.loads(out)            # must be valid, as on the site
            with open(dst, 'w', encoding='utf-8') as f:
                f.write(out)
        total += os.path.getsize(dst)
    with open(os.path.join(OUT, 'build.txt'), 'w') as f:
        f.write(BUILD)
    print(f'{len(site_files())} files, {total // 1024} KB, build {BUILD} → {os.path.relpath(OUT, REPO)}')


if __name__ == '__main__':
    main()
