#!/usr/bin/env python3
"""Check a production Hugo build: archives, local links, headings, remote assets."""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "public"
ORIGIN = "https://yangshuaiwang.github.io"
PARAMS = (ROOT / "config/_default/params.yaml").read_text()
GA_ID = re.search(r'^\s+measurement_id:\s*"([A-Z0-9-]*)"', PARAMS, re.M).group(1)
GA_SCRIPT = f"https://www.googletagmanager.com/gtag/js?id={GA_ID}" if GA_ID else ""


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.remote_assets = []
        self.scripts = []
        self.ids = set()
        self.duplicate_ids = []
        self.h1 = 0
        self.citations = []
        self.in_citation = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            if a["id"] in self.ids:
                self.duplicate_ids.append(a["id"])
            self.ids.add(a["id"])
        if tag == "h1":
            self.h1 += 1
        if tag == "script" and a.get("src"):
            self.scripts.append((a["src"], "async" in a))
        if tag == "article" and "academic-citation" in a.get("class", ""):
            self.in_citation = True
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
            if self.in_citation and a["href"].startswith("/publications/"):
                self.citations.append(a["href"])
        if tag in ("script", "img", "source", "iframe"):
            asset = a.get("src", "")
        elif tag == "link" and a.get("rel") in ("stylesheet", "preload", "modulepreload"):
            asset = a.get("href", "")
        else:
            asset = ""
        if asset:
            self.links.append(asset)
            u = urlsplit(asset)
            if u.netloc and u.netloc != urlsplit(ORIGIN).netloc:
                self.remote_assets.append(asset)

    def handle_endtag(self, tag):
        if tag == "article":
            self.in_citation = False


def main():
    errors = []
    pages = {p: Page(p.read_text()) for p in SITE.rglob("*.html")}
    if not pages:
        raise SystemExit("No HTML build found. Run hugo --cleanDestinationDir first.")
    for file, page in pages.items():
        relative = file.relative_to(SITE).as_posix()
        base = ORIGIN + "/" + relative.removesuffix("index.html")
        for href in page.links:
            url = urlsplit(urljoin(base, href))
            if url.scheme not in ("http", "https") or url.netloc != urlsplit(ORIGIN).netloc:
                continue
            target = SITE / unquote(url.path).lstrip("/")
            if target.is_dir() or url.path.endswith("/"):
                target /= "index.html"
            if not target.exists():
                errors.append(f"{relative}: missing local target {href}")
            elif url.fragment and target in pages and unquote(url.fragment) not in pages[target].ids:
                errors.append(f"{relative}: missing anchor {href}")
        for duplicate in page.duplicate_ids:
            errors.append(f"{relative}: duplicate element id {duplicate}")
        for url in page.remote_assets:
            if not GA_SCRIPT or url != GA_SCRIPT:
                errors.append(f"{relative}: unexpected external runtime asset {url}")
        # Canonical content pages (not aliases) must have exactly one async tag.
        if GA_SCRIPT and page.h1:
            tags = [is_async for url, is_async in page.scripts if url == GA_SCRIPT]
            if tags != [True]:
                errors.append(f"{relative}: expected exactly one async GA4 tag")
        if relative == "site-statistics/google-sites/index.html":
            if page.remote_assets or any("gtag" in url for url, _ in page.scripts):
                errors.append(f"{relative}: embedded card must not send analytics or load remote assets")
            if "visitor-statistics" not in page.ids:
                errors.append(f"{relative}: missing visitor statistics card")

    cv_pdf = SITE / "files/Yangshuai_Wang_CV.pdf"
    if cv_pdf.exists() or (SITE / "cv/index.html").exists():
        errors.append("The CV must not be publicly deployed")

    source = json.loads((ROOT / "_extraction/source-data.json").read_text())
    if (SITE / "preprints/index.html").exists():
        errors.append("The Preprints archive must not be publicly deployed")
    for record in source["preprints"]:
        if (SITE / "publications" / record["slug"] / "index.html").exists():
            errors.append(f"Preprint still publicly deployed: {record['slug']}")
    for kind in ("book", "thesis"):
        if not (SITE / "publications" / source[kind]["slug"] / "index.html").exists():
            errors.append(f"Missing public {kind} detail page")
    for path in ["index.html", "publications/index.html", "teaching/index.html", "conferences/index.html"]:
        page = pages.get(SITE / path)
        if not page or page.h1 != 1:
            errors.append(f"{path}: expected exactly one h1")
        if not page or "visitor-statistics" not in page.ids:
            errors.append(f"{path}: missing visitor statistics footer")

    if SITE / "site-statistics/google-sites/index.html" not in pages:
        errors.append("Missing standalone Google Sites statistics card")

    selected = json.loads((ROOT / "data/selected_publications.json").read_text())
    allowed = {r["slug"] for r in source["publications"]}
    if len(selected) != 10 or len(set(selected)) != 10 or not set(selected) <= allowed:
        errors.append("Expected ten distinct selected publications from the checked source")
    expected = [f"/publications/{slug}/" for slug in selected]
    page = pages.get(SITE / "publications/index.html")
    if not page or page.citations != expected:
        errors.append("publications/index.html: selection order or membership differs from the curated list")

    if errors:
        print("\n".join(sorted(set(errors))))
        return 1
    print(f"PASS: {len(pages)} HTML files; internal links and anchors resolve; no unexpected remote runtime assets.")
    if GA_SCRIPT:
        print(f"PASS: one asynchronous {GA_ID} tag per content page; other runtime assets remain local.")
    print(f"PASS: {len(selected)} selected publications appear in order; book and thesis details remain available; preprints stay unpublished.")
    print("PASS: each main page has one h1.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
