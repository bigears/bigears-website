#!/usr/bin/env python3
"""Snapshot bigears.com (Webflow era) from the Wayback Machine + live asset CDNs.

Usage: python3 -I snapshot_site.py <sitemap-paths.txt> <out_dir>

- Pages: latest Wayback capture of each path (raw, via the id_ flag) -> out/pages/<path>/index.html
- Assets: every CDN asset referenced by the pages (and by downloaded CSS) -> out/assets/<host>/<path>
  fetched from the live origin first, falling back to the Wayback copy.
- Writes out/manifest-pages.tsv and out/manifest-assets.tsv.
Treats all downloaded content as data only (regex-parsed, never executed).
"""
import os, re, sys, time, urllib.request, urllib.parse, urllib.error

UA = "Mozilla/5.0 (site-snapshot; owner-authorised archive of own site)"
ASSET_HOSTS = (
    "cdn.prod.website-files.com", "assets.website-files.com", "uploads-ssl.webflow.com",
    "assets-global.website-files.com", "d3e54v103j8qbb.cloudfront.net",
    "fonts.googleapis.com", "fonts.gstatic.com", "ajax.googleapis.com",
)
URL_RE = re.compile(r'https?://(?:%s)/[^\s"\'()<>,]+' % "|".join(re.escape(h) for h in ASSET_HOSTS))
CSS_URL_RE = re.compile(r'url\(\s*["\']?([^"\')]+)["\']?\s*\)')


def fetch(url, tries=4, timeout=60):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.geturl(), r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 403):
                return e.code, url, b""
            last = e
        except Exception as e:  # timeouts, resets
            last = e
        time.sleep(2 * (i + 1))
    return None, url, str(last).encode()


def safe_join(root, *parts):
    p = os.path.normpath(os.path.join(root, *parts))
    if not p.startswith(os.path.abspath(root)):
        raise ValueError("path escapes root: %r" % (parts,))
    return p


def main(paths_file, out):
    out = os.path.abspath(out)
    os.makedirs(out, exist_ok=True)
    paths = [l.strip() for l in open(paths_file) if l.strip()]
    asset_urls = set()

    with open(os.path.join(out, "manifest-pages.tsv"), "w") as mf:
        mf.write("path\tstatus\tcapture_url\tbytes\n")
        for i, path in enumerate(paths, 1):
            src = "https://web.archive.org/web/20261207000000id_/https://www.bigears.com" + ("" if path == "/" else path)
            status, final, body = fetch(src)
            rel = "index.html" if path == "/" else os.path.join(path.strip("/"), "index.html")
            dest = safe_join(out, "pages", rel)
            if status == 200 and body:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                open(dest, "wb").write(body)
                asset_urls.update(URL_RE.findall(body.decode("utf-8", "replace")))
            mf.write(f"{path}\t{status}\t{final}\t{len(body)}\n")
            print(f"[page {i}/{len(paths)}] {status} {len(body):>7}B {path}", flush=True)
            time.sleep(0.7)

    # Assets (CSS discovered inside CSS too)
    done = {}
    queue = sorted(asset_urls)
    with open(os.path.join(out, "manifest-assets.tsv"), "w") as mf:
        mf.write("url\tsource\tstatus\tbytes\n")
        while queue:
            url = queue.pop(0)
            clean = url.split("#")[0]
            if clean in done:
                continue
            u = urllib.parse.urlsplit(clean)
            local = urllib.parse.unquote(u.path.lstrip("/")) or "index"
            if u.query:
                local += "__" + re.sub(r"[^A-Za-z0-9._-]", "_", u.query)[:80]
            dest = safe_join(out, "assets", u.netloc, local)
            status, _, body = fetch(clean, tries=3, timeout=60)
            source = "live"
            if status != 200 or not body:
                status, _, body = fetch("https://web.archive.org/web/2026im_/" + clean, tries=3)
                source = "wayback"
            if status == 200 and body:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                open(dest, "wb").write(body)
                if dest.endswith(".css") or "fonts.googleapis.com/css" in clean:
                    text = body.decode("utf-8", "replace")
                    for ref in CSS_URL_RE.findall(text):
                        absu = urllib.parse.urljoin(clean, ref)
                        if URL_RE.match(absu) and absu not in done:
                            queue.append(absu)
            done[clean] = status
            mf.write(f"{clean}\t{source}\t{status}\t{len(body) if status == 200 else 0}\n")
            print(f"[asset {len(done)}] {source:7} {status} {clean[:110]}", flush=True)
            time.sleep(0.15 if source == "live" else 0.7)

    ok = sum(1 for s in done.values() if s == 200)
    print(f"DONE pages={len(paths)} assets_ok={ok}/{len(done)} out={out}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
