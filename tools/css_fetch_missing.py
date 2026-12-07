#!/usr/bin/env python3
"""Fetch assets referenced by the snapshot's CSS that aren't saved yet. Usage: python3 -I css_fetch_missing.py <snapshot_dir>"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_site import css_urls, CDN_RE, local_rel
from snapshot_site import fetch
snap = os.path.abspath(sys.argv[1]); want = set()
for dp, _, fs in os.walk(os.path.join(snap, "assets")):
    for f in fs:
        if f.endswith(".css"):
            for _, u in css_urls(open(os.path.join(dp, f), encoding="utf-8", errors="replace").read()):
                if CDN_RE.fullmatch(u):
                    want.add(u)
missing = [u for u in sorted(want) if not os.path.isfile(os.path.join(snap, "assets", *local_rel(u)))]
print(f"css-referenced CDN assets={len(want)} missing={len(missing)}")
with open(os.path.join(snap, "manifest-assets.tsv"), "a") as mf:
    for u in missing:
        st, _, body = fetch(u, tries=3); src = "live"
        if st != 200 or not body:
            st, _, body = fetch("https://web.archive.org/web/2026im_/" + u, tries=3); src = "wayback"
        if st == 200 and body:
            dest = os.path.join(snap, "assets", *local_rel(u)); os.makedirs(os.path.dirname(dest), exist_ok=True)
            open(dest, "wb").write(body)
        mf.write(f"{u}\t{src}\t{st}\t{len(body) if st == 200 else 0}\n"); print(f"  {src:7} {st} {u[:120]}"); time.sleep(0.2)
