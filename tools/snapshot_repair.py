#!/usr/bin/env python3
"""Repair pass for the bigears.com snapshot.

Usage: python3 -I snapshot_repair.py <out_dir>

1. Re-fetch pages whose manifest status isn't 200 (except known-dead ones) with longer back-off.
2. Re-extract asset URLs from ALL saved pages with a parenthesis-safe extractor
   (filenames like 'image (1).png'), and download any not yet saved OK.
Appends results to the manifests. Downloaded content is treated as data only.
"""
import os, re, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snapshot_site import fetch, safe_join, ASSET_HOSTS, CSS_URL_RE

HOSTS = "|".join(re.escape(h) for h in ASSET_HOSTS)
# Stop only at quotes, whitespace and angle brackets; parentheses are allowed inside filenames.
URL_RE = re.compile(r'https?://(?:%s)/[^\s"\'<>]+' % HOSTS)
SKIP_PAGES = {"/user-account"}


def tidy(u):
    # Drop trailing punctuation picked up from srcset/CSS contexts, keeping balanced parentheses.
    for ent in ("&quot;", "&#34;", "&#39;", "&#x27;", "&apos;"):
        u = u.split(ent)[0]
    u = u.rstrip(",;")
    while u.endswith(")") and u.count(")") > u.count("("):
        u = u[:-1]
    return u.replace("&amp;", "&")


def local_path(out, url):
    u = urllib.parse.urlsplit(url)
    local = urllib.parse.unquote(u.path.lstrip("/")) or "index"
    if u.query:
        local += "__" + re.sub(r"[^A-Za-z0-9._-]", "_", u.query)[:80]
    return safe_join(out, "assets", u.netloc, local)


def main(out):
    out = os.path.abspath(out)
    pm = os.path.join(out, "manifest-pages.tsv")
    rows = [l.rstrip("\n").split("\t") for l in open(pm)][1:]
    latest = {}
    for r in rows:
        latest[r[0]] = r  # later rows (repairs) win
    for path, r in sorted(latest.items()):
        if r[1] == "200" or path in SKIP_PAGES:
            continue
        src = "https://web.archive.org/web/20261207000000id_/https://www.bigears.com" + ("" if path == "/" else path)
        status, final, body = fetch(src, tries=6, timeout=120)
        rel = "index.html" if path == "/" else os.path.join(path.strip("/"), "index.html")
        if status == 200 and body:
            dest = safe_join(out, "pages", rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            open(dest, "wb").write(body)
        with open(pm, "a") as mf:
            mf.write(f"{path}\t{status}\t{final}\t{len(body)}\n")
        print(f"[page retry] {status} {len(body):>7}B {path}", flush=True)
        time.sleep(3)

    am = os.path.join(out, "manifest-assets.tsv")
    ok = {l.split("\t")[0] for l in list(open(am))[1:] if l.split("\t")[2] == "200"}
    wanted = set()
    for root, _, files in os.walk(os.path.join(out, "pages")):
        for f in files:
            text = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
            wanted.update(tidy(u) for u in URL_RE.findall(text))
    queue = sorted(u for u in wanted if u.split("#")[0] not in ok)
    print(f"assets referenced={len(wanted)} already_ok={len(wanted) - len(queue)} to_fetch={len(queue)}", flush=True)
    done = set()
    with open(am, "a") as mf:
        while queue:
            url = queue.pop(0).split("#")[0]
            if url in done or url in ok:
                continue
            done.add(url)
            status, _, body = fetch(url, tries=3)
            source = "live"
            if status != 200 or not body:
                status, _, body = fetch("https://web.archive.org/web/2026im_/" + url, tries=3)
                source = "wayback"
            if status == 200 and body:
                dest = local_path(out, url)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                open(dest, "wb").write(body)
                if dest.endswith(".css"):
                    for ref in CSS_URL_RE.findall(body.decode("utf-8", "replace")):
                        absu = tidy(urllib.parse.urljoin(url, ref))
                        if URL_RE.fullmatch(absu) and absu not in ok and absu not in done:
                            queue.append(absu)
            mf.write(f"{url}\t{source}\t{status}\t{len(body) if status == 200 else 0}\n")
            print(f"[asset repair] {source:7} {status} {url[:120]}", flush=True)
            time.sleep(0.15 if source == "live" else 0.7)
    print("REPAIR DONE", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
