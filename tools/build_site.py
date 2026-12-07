#!/usr/bin/env python3
"""Build the static bigears.com site from the Webflow-era snapshot.

Usage: python3 -I build_site.py <snapshot_dir> <redirects.tsv> <out_dir>

- Pages: every path in the Feb-2026 sitemap, minus dropped pages, -> out/<path>/index.html
- Assets: Webflow-CDN URLs rewritten to /assets/<host>/<path>; only referenced files copied.
- Forms: /contact-us embeds the Google Form; other enquiry forms become a "Get in touch" button.
- Removes reCAPTCHA, swaps Embedly wrappers for direct YouTube embeds, makes self-links relative.
- Adds redirect pages (from Webflow's 301 list), 404.html, sitemap.xml, robots.txt, .nojekyll.
Snapshot content is treated as data: parsed with regexes, never executed.
"""
import html as htmllib, json, os, re, shutil, sys, urllib.parse

SITE = "https://www.bigears.com"
GOOGLE_FORM = "https://docs.google.com/forms/d/e/1FAIpQLSdAP0Xldb9rF9k8hP3qVQKwBH7069CHIFSu7-UaY8fV10kprQ/viewform"
DROP = {"/log-in", "/sign-up", "/reset-password", "/update-password", "/access-denied",
        "/user-account", "/styleguide", "/thank-you",
        "/work-for-us"}  # vacancy closed (2026-12-07)
# Redirects added for pages removed in this rebuild (in addition to Webflow's 301 list).
EXTRA_REDIRECTS = [("/work-for-us", "/about")]
CDN_HOSTS = ("cdn.prod.website-files.com", "assets.website-files.com", "assets-global.website-files.com",
             "uploads-ssl.webflow.com", "d3e54v103j8qbb.cloudfront.net", "ajax.googleapis.com")
CDN_RE = re.compile(r'https?://(?:%s)/[^\s"\'<>]+' % "|".join(re.escape(h) for h in CDN_HOSTS))
CTA_CLASS = "button-3 button-4 w-button"
BUILD_YEAR = __import__("datetime").date.today().year

warnings = []


def split_url_token(tok):
    """Split a regex match into (url, trailing_text_to_keep)."""
    core = tok
    for ent in ("&quot;", "&#34;", "&#39;", "&#x27;", "&apos;"):
        core = core.split(ent)[0]
    core = core.rstrip(",;")
    while core.endswith(")") and core.count(")") > core.count("("):
        core = core[:-1]
    return core, tok[len(core):]


def local_rel(url):
    """Mirror of the snapshot's file naming: assets/<host>/<unquoted path>[__query]."""
    u = urllib.parse.urlsplit(url)
    rel = urllib.parse.unquote(u.path.lstrip("/")) or "index"
    if u.query:
        rel += "__" + re.sub(r"[^A-Za-z0-9._-]", "_", u.query)[:80]
    return u.netloc, rel


CSS_URL_FULL = re.compile(r'url\(\s*(?:"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'|((?:\\.|[^)\\\s])*))\s*\)')


def css_unescape(u):
    return re.sub(r'\\(.)', r'\1', u)


def css_urls(text):
    """Yield (match, url) for every url(...) in CSS, handling quotes and backslash escapes."""
    for m in CSS_URL_FULL.finditer(text):
        raw = next(g for g in m.groups() if g is not None)
        yield m, css_unescape(raw).strip()


def rewrite_css(text, assets, where, missing):
    out, pos = [], 0
    for m, url in css_urls(text):
        if not CDN_RE.fullmatch(url):
            continue
        host, rel = local_rel(url)
        if not os.path.isfile(os.path.join(assets.snap, "assets", host, rel)):
            missing.add(url)
            continue
        assets.used.add((host, rel))
        out.append(text[pos:m.start()]); out.append('url("/assets/' + host + "/" + urllib.parse.quote(rel) + '")')
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


class Assets:
    def __init__(self, snap):
        self.snap = snap
        self.used = set()  # (host, rel)

    def rewrite(self, text, where):
        def sub(m):
            url, tail = split_url_token(m.group(0))
            host, rel = local_rel(url.replace("&amp;", "&"))
            if not os.path.isfile(os.path.join(self.snap, "assets", host, rel)):
                warnings.append(f"{where}: asset not in snapshot, left as-is: {url[:120]}")
                return m.group(0)
            self.used.add((host, rel))
            return "/assets/" + host + "/" + urllib.parse.quote(rel) + tail
        return CDN_RE.sub(sub, text)


# Stops at '&' too (&quot; around inline-style URLs); quote() encodes any real '&' in a name as %26.
# Only this site's files: '/assets/' right after a quote, '=' (unquoted attribute), '(', ';' (&quot;), space or
# comma, or after bigears.com. NOT after another host (e.g. privacy.org.nz/assets/...).
LOCAL_REF_RE = re.compile(r'(?:(?<=["\'=(;\s,])|(?<=bigears\.com))/assets/([A-Za-z0-9.-]+)/([^"\'\s<>)&]+)')


def local_refs(text, snap, where):
    """(host, rel) of every /assets/ file a finished page or stylesheet references."""
    found = set()
    for host, qrel in LOCAL_REF_RE.findall(text):
        rel = urllib.parse.unquote(qrel)
        if os.path.isfile(os.path.join(snap, "assets", host, rel)):
            found.add((host, rel))
        else:
            warnings.append(f"{where}: /assets/{host}/{qrel[:100]} not in snapshot")
    return found


def norm_path(p):
    """'/about' -> '/about/', '/' -> '/'. Leaves files (with a dot in the last segment) alone."""
    if p in ("", "/"):
        return "/"
    last = p.rstrip("/").rsplit("/", 1)[-1]
    if "." in last:
        return p
    return p.rstrip("/") + "/"


def element_span(s, start):
    """Given index of a '<div', return the end index of its matching '</div>'."""
    depth = 0
    for m in re.finditer(r'<div\b|</div\s*>', s[start:]):
        depth += 1 if m.group(0).startswith("<div") else -1
        if depth == 0:
            return start + m.end()
    raise ValueError("unbalanced div")


def replace_forms(s, page):
    out, pos, n = [], 0, 0
    for m in re.finditer(r'<div\b[^>]*class="[^"]*\bw-form\b[^"]*"[^>]*>', s):
        if m.start() < pos:
            continue  # nested inside a block we already replaced
        end = element_span(s, m.start())
        idm = re.search(r'\bid="([^"]+)"', m.group(0))
        id_attr = f' id="{idm.group(1)}"' if idm else ""
        if page == "/contact-us":
            repl = (f'<div{id_attr} class="contact-google-form">'
                    f'<iframe src="{GOOGLE_FORM}?embedded=true" title="Contact BigEars" width="100%" height="820" '
                    f'style="border:0;max-width:640px;" loading="lazy">Loading the contact form…</iframe>'
                    f'<p style="margin-top:12px;">Form not loading? <a href="{GOOGLE_FORM}" target="_blank" rel="noopener">'
                    f'Open the contact form in a new tab</a>.</p></div>')
        else:
            repl = (f'<div{id_attr} class="contact-cta" style="padding:24px 0;">'
                    f'<a href="/contact-us/" class="{CTA_CLASS}">Get in touch</a></div>')
        out.append(s[pos:m.start()]); out.append(repl); pos = end; n += 1
    out.append(s[pos:])
    return "".join(out), n


def embedly_to_youtube(s):
    def sub(m):
        src = htmllib.unescape(m.group(1))
        q = urllib.parse.parse_qs(urllib.parse.urlsplit("https:" + src if src.startswith("//") else src).query)
        yt = q.get("src", [""])[0]
        if "youtube.com/embed/" not in yt:
            warnings.append(f"embedly iframe without a YouTube src left unchanged: {src[:100]}")
            return m.group(0)
        return 'src="' + htmllib.escape(yt.replace("http://", "https://"), quote=True) + '"'
    return re.sub(r'src="((?:https?:)?//cdn\.embedly\.com/widgets/media\.html\?[^"]+)"', sub, s)


def fix_self_links(s, known):
    def href(m):
        path, rest = m.group(2) or "/", m.group(3) or ""
        if path in known or path.rstrip("/") in known:
            path = norm_path(path)
        return f'href="{path}{rest}"'
    s = re.sub(r'href="https?://(www\.)?bigears\.com(/[^"#?]*)?([?#][^"]*)?"', href, s)

    def rel(m):
        path, rest = m.group(1), m.group(2) or ""
        if path in known or path.rstrip("/") in known:
            return f'href="{norm_path(path)}{rest}"'
        return m.group(0)
    return re.sub(r'href="(/[^"#?]*)([?#][^"]*)?"', rel, s)


LD_RE = re.compile(r'(<script[^>]*type="application/ld\+json"[^>]*>)(.*?)(</script>)', re.S)
# Business data: no email or phone (spam), and the old Wellington office is gone (2026-12-07).
# Without a street address it is no longer a LocalBusiness, so publish it as an Organization.
LD_DROP = ("telephone", "email", "address", "geo", "hasMap", "openingHoursSpecification")


def scrub_business_data(s, page):
    def sub(m):
        try:
            d = json.loads(m.group(2))
        except ValueError:
            warnings.append(f"{page}: JSON-LD not parseable, left as is")
            return m.group(0)
        if not isinstance(d, dict) or d.get("@type") != "LocalBusiness":
            return m.group(0)
        for k in LD_DROP:
            d.pop(k, None)
        d["@type"] = "Organization"
        body = json.dumps(d, indent=2, ensure_ascii=False).replace("</", "<\\/")
        return m.group(1) + "\n" + body + "\n" + m.group(3)
    return LD_RE.sub(sub, s)


def transform(s, page, assets, known):
    s = assets.rewrite(s, page)
    s = re.sub(r'<script[^>]*src="https://www\.google\.com/recaptcha/api\.js"[^>]*>\s*</script>', "", s)
    s, nforms = replace_forms(s, page)
    s = embedly_to_youtube(s)
    # Remove links to the dropped job page (footer).
    s = re.sub(r'<a [^>]*href="(?:https?://(?:www\.)?bigears\.com)?/work-for-us/?"[^>]*>.*?</a>', '', s, flags=re.S)
    s = fix_self_links(s, known)
    # Drop preconnect hints to the old CDNs.
    s = re.sub(r'<link href="https://(?:cdn\.prod\.website-files\.com|assets-global\.website-files\.com|d3e54v103j8qbb\.cloudfront\.net)"[^>]*rel="preconnect"[^>]*/?>', "", s)
    # Structured data (JSON-LD) must use absolute URLs.
    s = re.sub(r'("(?:image|logo|url)"\s*:\s*")/assets/', r'\1' + SITE + "/assets/", s)
    s = scrub_business_data(s, page)
    # Footer "Address" column: neither address on it is current (2026-12-07), so the whole column goes.
    s = re.sub(r'<div id="[^"]*" class="footer-block"><div class="title-small">Address</div>(?:<a [^>]*>.*?</a>)*</div>',
               "", s, flags=re.S)
    for left in ("The Terrace", "Po Box 6945", 'title-small">Address<'):
        if left in s:
            warnings.append(f"{page}: {left!r} still present after scrub")
    # Copyright: just the current year (2026-12-07). The script updates it each January; the build
    # year shows if scripts are off.
    s, n = re.subn(r'<div class="footer-copyright-center">Copyright © 20\d\d Bigears ltd</div>',
                   f'<div class="footer-copyright-center">Copyright © <span class="copyright-year">{BUILD_YEAR}</span>'
                   ' BigEars Ltd</div><script>document.querySelectorAll(".copyright-year").forEach(function(e)'
                   '{e.textContent=new Date().getFullYear()})</script>', s)
    if "footer-copyright-center" in s and not n:
        warnings.append(f"{page}: copyright line not updated")
    # Our own small stylesheet, loaded after Webflow's so it wins (see OVERRIDES_CSS).
    s, n = re.subn(r'(<link href="/assets/[^"]*/css/bigears-22\.webflow[^"]*\.css"[^>]*>)',
                   r'\1<link href="/css/overrides.css" rel="stylesheet" type="text/css"/>', s, count=1)
    if not n:
        warnings.append(f"{page}: Webflow stylesheet link not found; overrides.css not added")
    # Footer social icons (Twitter, LinkedIn, Facebook) all link to "#": remove them (2026-12-07).
    s = re.sub(r'<a href="#" class="footer-social-link[^"]*">.*?</a>', "", s, flags=re.S)
    s = s.replace('<div class="footer-social-block"></div>', "")
    if "footer-social" in s:
        warnings.append(f"{page}: footer social icons still present")
    # Home-page banner: CSS draws it up to 1200px wide on desktop, but Webflow's sizes hint said 320px, so
    # browsers fetched the 500/800px file and stretched it (blurry). Hint now matches the CSS breakpoints.
    s = re.sub(r'(<img [^>]*_bigears-banner\.webp"[^>]*sizes=")\(max-width: 479px\) 100vw, 320px(")',
               r'\1(max-width: 479px) 100vw, (max-width: 991px) 320px, 1200px\2', s)
    # Pre-existing content bugs: a link pointing into the Webflow editor, and an email written as a web link.
    s = re.sub(r'href="https://webflow\.com/design/[^"#]*#(https?://[^"]+)"', r'href="\1"', s)
    s = s.replace('href="http://privacy@bigears.com./"', 'href="mailto:privacy@bigears.com"')
    # Social/meta tags must stay absolute.
    s = re.sub(r'(<meta[^>]+content=")/assets/', r'\1' + SITE + "/assets/", s)
    return s, nforms


def redirect_page(target):
    t = norm_path(target)
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<title>Redirecting…</title><link rel="canonical" href="{SITE}{t}">'
            '<meta name="robots" content="noindex">'
            f'<meta http-equiv="refresh" content="0; url={t}">'
            f'<script>location.replace("{t}" + location.hash);</script></head>'
            f'<body><p>This page has moved to <a href="{t}">{SITE}{t}</a>.</p></body></html>\n')


OVERRIDES_CSS = """/* Site fixes on top of the Webflow stylesheet (loaded after it). */

/* Yellow buttons: Webflow made some labels bold with <strong> ("Find out more") and left others thin
   ("Contact us", "Explore"), which are hard to read white-on-yellow. Make them all bold (2026-12-07). */
.button, .button-2 { font-weight: 700; }
.button strong, .button-2 strong { font-weight: inherit; }
"""

NOT_FOUND = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found | BigEars</title><meta name="robots" content="noindex">
<style>body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;display:flex;min-height:100vh;
align-items:center;justify-content:center;background:#f7f7f8;color:#1d1d1f}main{max-width:520px;padding:32px;text-align:center}
h1{font-size:28px;margin:0 0 12px}p{color:#555;line-height:1.5}a{color:#0b5fff}</style></head>
<body><main><h1>Sorry, we can't find that page</h1>
<p>It may have moved. Try the <a href="/">BigEars home page</a>, our <a href="/blog/">blog</a>,
or <a href="/contact-us/">get in touch</a>.</p></main></body></html>
"""


def main(snap, redirects_tsv, out):
    snap, out = os.path.abspath(snap), os.path.abspath(out)
    if os.path.exists(out) and os.listdir(out):
        sys.exit(f"refusing to build into non-empty {out}")
    os.makedirs(out, exist_ok=True)
    sitemap = [l.strip() for l in open(os.path.join(snap, "sitemap-2026-02-10-paths.txt")) if l.strip()]
    pages = [p for p in sitemap if p not in DROP]
    redirects = [l.rstrip("\n").split("\t") for l in list(open(redirects_tsv))[1:] if l.strip()]
    redirects += EXTRA_REDIRECTS
    known = set(pages) | {o for o, _ in redirects}
    assets = Assets(snap)
    report = []
    needed = set()  # assets referenced by the FINISHED pages (after removals), not by the snapshot

    for p in pages:
        src = os.path.join(snap, "pages", "index.html" if p == "/" else os.path.join(p.strip("/"), "index.html"))
        s = open(src, encoding="utf-8", errors="replace").read()
        s, nforms = transform(s, p, assets, known)
        needed |= local_refs(s, snap, p)
        dest = os.path.join(out, "index.html" if p == "/" else os.path.join(p.strip("/"), "index.html"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, "w", encoding="utf-8").write(s)
        report.append(f"page {p}  forms_replaced={nforms}")

    for old, new in redirects:
        dest = os.path.join(out, old.strip("/"), "index.html")
        if os.path.exists(dest):
            warnings.append(f"redirect {old} collides with a page; skipped")
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, "w", encoding="utf-8").write(redirect_page(new))

    # Copy only the assets the finished pages use; rewrite CDN URLs inside CSS (and pick up what CSS references).
    pending, copied, css_missing = list(needed), set(), set()
    while pending:
        host, rel = pending.pop()
        if (host, rel) in copied:
            continue
        copied.add((host, rel))
        srcf, dst = os.path.join(snap, "assets", host, rel), os.path.join(out, "assets", host, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if rel.endswith(".css"):
            css = rewrite_css(open(srcf, encoding="utf-8", errors="replace").read(), assets, f"css {rel}", css_missing)
            open(dst, "w", encoding="utf-8").write(css)
            pending.extend(local_refs(css, snap, f"css {rel}"))
        else:
            shutil.copyfile(srcf, dst)

    open(os.path.join(out, "404.html"), "w").write(NOT_FOUND)
    os.makedirs(os.path.join(out, "css"), exist_ok=True)
    open(os.path.join(out, "css", "overrides.css"), "w").write(OVERRIDES_CSS)
    open(os.path.join(out, ".nojekyll"), "w").write("")
    open(os.path.join(out, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n")
    urls = "".join(f"  <url><loc>{SITE}{norm_path(p)}</loc></url>\n" for p in pages)
    open(os.path.join(out, "sitemap.xml"), "w").write(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + urls + "</urlset>\n")

    print("\n".join(report))
    print(f"pages={len(pages)} redirects={len(redirects)} assets_copied={len(copied)}")
    for u in sorted(css_missing):
        warnings.append("css asset missing from snapshot (left on Webflow CDN): " + u[:140])
    print("WARNINGS:" if warnings else "no warnings")
    for w in sorted(set(warnings)):
        print("  " + w)


if __name__ == "__main__":
    main(*sys.argv[1:4])
