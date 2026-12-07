#!/usr/bin/env python3
"""Check a built static site: every local reference resolves, no Webflow CDN left, external hosts listed.

Usage: python3 -I check_site.py <site_dir>
"""
import collections, html, os, re, sys, urllib.parse

# Quoted, single-quoted or unquoted attribute values (some pages have src=/assets/... with no quotes).
ATTR_RE = re.compile(r'\b(?:href|src|data-src|poster)=(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))')
SRCSET_RE = re.compile(r'\bsrcset="([^"]*)"')
CSSURL_RE = re.compile(r'url\(\s*["\']?([^"\')]+)["\']?\s*\)')
WEBFLOW_RE = re.compile(r'https?://(?:[a-z0-9.-]*website-files\.com|uploads-ssl\.webflow\.com|d3e54v103j8qbb\.cloudfront\.net|cdn\.embedly\.com|www\.google\.com/recaptcha)')


def resolve(root, ref_path):
    p = urllib.parse.unquote(ref_path.split("#")[0].split("?")[0])
    full = os.path.normpath(os.path.join(root, p.lstrip("/")))
    if p.endswith("/") or os.path.isdir(full):
        return os.path.isfile(os.path.join(full, "index.html"))
    return os.path.isfile(full)


def main(root):
    root = os.path.abspath(root)
    broken, external, webflow_left = collections.defaultdict(set), collections.Counter(), collections.defaultdict(set)
    nfiles = 0
    for dp, _, fs in os.walk(os.path.join(root)):
        for f in fs:
            if not f.endswith((".html", ".css")):
                continue
            nfiles += 1
            path = os.path.join(dp, f)
            where = "/" + os.path.relpath(path, root)
            text = open(path, encoding="utf-8", errors="replace").read()
            refs = [a or b or c for a, b, c in ATTR_RE.findall(text)] + CSSURL_RE.findall(text)
            for ss in SRCSET_RE.findall(text):
                refs += [c.strip().split()[0] for c in ss.split(",") if c.strip()]
            for r in refs:
                r = html.unescape(r).strip().strip('"\'')
                if not r or r.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
                    continue
                if r.startswith(("http://", "https://", "//")):
                    host = urllib.parse.urlsplit(r if not r.startswith("//") else "https:" + r).netloc
                    external[host] += 1
                    if host in ("bigears.com", "www.bigears.com") and "http-equiv=\"refresh\"" not in text:
                        broken[where].add("absolute self-link " + r[:100])
                    continue
                base = r if r.startswith("/") else os.path.join(os.path.dirname(where), r)
                if not resolve(root, base):
                    broken[where].add(r[:140])
            for m in ([] if f.endswith(".js") else set(WEBFLOW_RE.findall(text))):
                webflow_left[m].add(where)
    print(f"checked {nfiles} html/css files")
    print(f"broken references: {sum(len(v) for v in broken.values())}")
    for w in sorted(broken):
        for r in sorted(broken[w])[:8]:
            print(f"  {w}: {r}")
    print("leftover Webflow/Embedly/reCAPTCHA references:", "none" if not webflow_left else "")
    for k, v in webflow_left.items():
        print(f"  {k}: {len(v)} files e.g. {sorted(v)[:4]}")
    print("external hosts referenced:")
    for h, n in external.most_common():
        print(f"  {n:5}  {h}")


if __name__ == "__main__":
    main(sys.argv[1])
