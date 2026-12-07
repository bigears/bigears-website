# bigears.com: static marketing site

The BigEars marketing site as plain static files, served by **GitHub Pages** at `https://www.bigears.com`.
It replaces the old Webflow site.

## Layout

- **`docs/`**: the website itself. GitHub Pages publishes this folder, so everything in it is public at bigears.com.
  - One folder per URL, each with an `index.html` (e.g. `docs/about/index.html` → `/about/`), including the
    blog posts (`post/…`) and case studies (`case-studies/…`).
  - `assets/`: images, fonts, CSS and JavaScript, copied from Webflow's CDN so the site no longer depends on Webflow.
    Sub-folders are named after the CDN they came from.
  - `css/overrides.css`: our own fixes, loaded after the Webflow stylesheet (e.g. bold text on all yellow buttons).
  - Redirect pages for old URLs (e.g. `/ourstory` → `/about/`). Each is a small page that forwards instantly and
    points search engines at the new address (GitHub Pages can't send real 301s).
  - `404.html`, `sitemap.xml`, `robots.txt`, `.nojekyll` (the last stops GitHub Pages running Jekyll).
- **`tools/`**: how `docs/` was generated (not published). See below.

## Editing

The content rarely changes, so make edits directly in the HTML under `docs/` and commit them. There's no build step.
The footer's copyright year updates itself each January.

## Previewing locally

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
# then open http://127.0.0.1:8000/
```

Check links and assets before committing:

```sh
python3 tools/check_site.py docs
```

## Contact form

There's no form on the site itself (Webflow's forms only ever attracted spam). `/contact-us/` embeds a
**Google Form**, and the product pages have a "Get in touch" button that links to it.

## How it was made (December 2026)

1. `tools/snapshot_site.py` and `tools/snapshot_repair.py` fetched each page in the Feb 2026 `sitemap.xml` from the
   Internet Archive, plus every asset from Webflow's CDN (`tools/css_fetch_missing.py` filled a few gaps). The raw
   snapshot is kept outside this repo.
2. `tools/build_site.py` turned the snapshot into `docs/`. It rewrote asset links to local copies; replaced the
   Webflow forms with the Google Form; removed reCAPTCHA, Embedly, login pages and contact details; and added
   redirect pages from `tools/webflow-301-redirects.tsv`.
3. `tools/check_site.py` checks that every local link and asset resolves, and that nothing still points at Webflow.

**Don't re-run `build_site.py` over `docs/`** unless you mean to regenerate the whole site from the snapshot. It
would discard any edits made in `docs/` since.
