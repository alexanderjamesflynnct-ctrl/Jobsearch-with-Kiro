#!/usr/bin/env python3
"""Find many more employers by mining the Common Crawl URL index (a public archive of web pages).

Workday employers live at https://<tenant>.wd<N>.myworkdayjobs.com/<site>; the crawl index can be searched
by URL pattern, so it lists real tenants without guessing. Each candidate is tested against the live job
board before it is kept, so only addresses that answer (and have at least one IT/management-looking
opening) get added to companies.json.

    python ats_harvest.py                      # dry run: harvest + test Workday employers, show what would be added
    python ats_harvest.py --execute            # also append them to companies.json
    python ats_harvest.py --ats workday,greenhouse,lever,ashby --execute
    python ats_harvest.py --max-add 300        # cap how many new employers one run adds (default 300)

Candidates are cached in harvest_cache.json, so re-runs only test what is new.
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ats_discovery as ad

HERE = Path(__file__).parent
CC = "https://index.commoncrawl.org"
UA = "job-tracker-harvest/1.0"

# URL pattern per board type, and how to read the employer out of a URL.
PATTERNS = {
    "workday": [f"*.wd{n}.myworkdayjobs.com" for n in (5, 1, 12, 3, 501, 103, 2, 4, 6, 7, 8, 9, 10, 11)],
    "greenhouse": ["boards.greenhouse.io/*", "job-boards.greenhouse.io/*"],
    "lever": ["jobs.lever.co/*"],
    "ashby": ["jobs.ashbyhq.com/*"],
}
SKIP_SLUGS = {"embed", "api", "static", "assets", "v1", "favicon.ico", "robots.txt", "sitemap.xml", "jobs", "login"}
SKIP_SITES = {"wday", "assets", "login", "favicon.ico", "robots.txt", "sitemap.xml", "calendar", "api"}
LOCALE = re.compile(r"^[a-z]{2}-[A-Za-z]{2}$")
# A Workday board is kept only if one of these searches returns something.
TEST_QUERIES = ["software", "director"]
# The index is sorted by reversed host, so collapsing on the first N characters of the key keeps roughly one
# row per employer instead of every job page (which is what made the first attempts time out).
COLLAPSE = 45


def http_text(url, timeout=90, tries=3):
    """GET with retries: the public index servers often answer 502/503/504 under load."""
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(4 * (2 ** attempt))
    raise last


def latest_crawls(n):
    info = json.loads(http_text(f"{CC}/collinfo.json"))
    return [c["id"] for c in info[:n]]


def _split_pattern(pattern):
    """'*.example.com' -> ('example.com', 'domain');  'host/*' -> ('host/', 'prefix')."""
    if pattern.startswith("*."):
        return pattern[2:], "domain"
    if pattern.endswith("*"):
        return pattern[:-1], "prefix"
    return pattern, "exact"


def crawl_urls(crawl, pattern, max_pages):
    """Yield URLs matching a pattern from one Common Crawl index, a page of results at a time."""
    target, mt = _split_pattern(pattern)
    base = (f"{CC}/{crawl}-index?url={urllib.parse.quote(target, safe='/')}&matchType={mt}"
            f"&output=json&fl=url&filter=status:200&collapse=urlkey:{COLLAPSE}")
    pages = None
    try:
        pages = min(int(json.loads(http_text(base + "&showNumPages=true")).get("pages", 1)), max_pages)
    except Exception as e:
        print(f"  {crawl} {pattern}: could not size ({e}); reading pages until they run out")
    limit = pages if pages is not None else max_pages
    if pages is not None:
        print(f"  {crawl} {pattern}: reading {pages} page(s)")
    misses = 0
    for p in range(limit):
        try:
            text = http_text(f"{base}&page={p}")
        except Exception as e:
            misses += 1
            print(f"    page {p} failed ({e})")
            if misses >= 3:
                print("    giving up on this index")
                return
            continue
        if not text.strip():
            if pages is None:
                return
            continue
        for line in text.splitlines():
            try:
                yield json.loads(line)["url"]
            except Exception:
                continue
        time.sleep(0.5)


def wayback_urls(pattern, max_rows):
    """Fallback: the Internet Archive's CDX index, one row per distinct URL."""
    target, mt = _split_pattern(pattern)
    url = (f"https://web.archive.org/cdx/search/cdx?url={urllib.parse.quote(target, safe='/')}&matchType={mt}"
           f"&fl=original&collapse=urlkey:{COLLAPSE}&filter=statuscode:200&output=json&limit={max_rows}")
    try:
        rows = json.loads(http_text(url, timeout=180))
    except Exception as e:
        print(f"  Internet Archive {pattern}: failed ({e})")
        return
    print(f"  Internet Archive {pattern}: {max(0, len(rows) - 1)} URLs")
    for r in rows[1:]:
        yield r[0]


def parse_workday(url):
    m = re.match(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(.*)", url, re.I)
    if not m:
        return None
    tenant, wd, rest = m.group(1).lower(), m.group(2).lower(), m.group(3)
    parts = [p for p in rest.split("?")[0].split("/") if p]
    if parts and LOCALE.match(parts[0]):
        parts = parts[1:]
    if not parts or parts[0].lower() in SKIP_SITES or "." in parts[0]:
        return None
    return {"ats": "workday", "tenant": tenant, "host": f"{tenant}.{wd}.myworkdayjobs.com", "site": parts[0],
            "name": tenant.replace("-", " ").title()}


def parse_slug(url, ats):
    parts = [p for p in urllib.parse.urlparse(url).path.split("/") if p]
    if not parts:
        return None
    slug = parts[0]
    if slug.lower() in SKIP_SLUGS or "." in slug:
        return None
    return {"ats": ats, "slug": slug, "name": slug.replace("-", " ").title()}


def key_of(c):
    return (c["ats"], c.get("host") or c["slug"].lower(), c.get("site", ""))


def test_workday(c):
    base = f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}/jobs"
    total = 0
    try:
        for q in TEST_QUERIES:
            d = ad._post_json(base, {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": q}, timeout=20)
            total += int(d.get("total") or 0)
    except Exception:
        return None
    return total


def test_slug(c):
    try:
        ad.PROBES[c["ats"]](c)
        return 1
    except Exception:
        return None


def test(c):
    n = test_workday(c) if c["ats"] == "workday" else test_slug(c)
    return c, n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ats", default="workday", help="comma list of: workday, greenhouse, lever, ashby (default workday)")
    ap.add_argument("--crawls", type=int, default=2, help="how many recent crawls to read (default 2; ones that time out are skipped)")
    ap.add_argument("--max-pages", type=int, default=40, help="index pages per pattern per crawl (default 40)")
    ap.add_argument("--max-add", type=int, default=300, help="cap on new employers added per run (default 300)")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--companies", default=str(HERE / "companies.json"))
    ap.add_argument("--cache", default=str(HERE / "harvest_cache.json"))
    ap.add_argument("--urls-file", help="text file of career-site URLs (one per line) to test in addition to / instead of the web index")
    ap.add_argument("--no-index", action="store_true", help="skip the web indexes; use only --urls-file")
    ap.add_argument("--execute", action="store_true", help="append the verified employers to companies.json")
    a = ap.parse_args(argv)

    kinds = [k.strip() for k in a.ats.split(",") if k.strip()]
    bad = [k for k in kinds if k not in PATTERNS]
    if bad:
        print("Unknown --ats:", ", ".join(bad)); return 2

    cache_path = Path(a.cache)
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"tested": {}}
    data = json.loads(Path(a.companies).read_text(encoding="utf-8"))
    have = {key_of(c) for c in data["companies"] if c.get("ats")}
    have_hosts = {c.get("host") for c in data["companies"] if c.get("host")}

    print("Reading the Common Crawl index...")
    found = {}
    def take(urls, kind):
        for url in urls:
            c = parse_workday(url) if kind == "workday" else parse_slug(url, kind)
            if c:
                found.setdefault(key_of(c), c)

    if a.urls_file:
        lines = Path(a.urls_file).read_text(encoding="utf-8").splitlines()
        for kind in kinds:
            take([l.strip() for l in lines if l.strip() and not l.startswith("#")], kind)
        print(f"Read {len(found)} from {a.urls_file}")
    for crawl in ([] if a.no_index else latest_crawls(a.crawls)):
        for kind in kinds:
            for pat in PATTERNS[kind]:
                take(crawl_urls(crawl, pat, a.max_pages), kind)
    if not a.no_index and len(found) < 50:
        print("Few results from Common Crawl; trying the Internet Archive index too...")
        for kind in kinds:
            for pat in PATTERNS[kind]:
                take(wayback_urls(pat, 200000), kind)
    print(f"Distinct employer addresses seen: {len(found)}")

    todo = [c for k, c in found.items() if k not in have and c.get("host") not in have_hosts and "|".join(map(str, k)) not in cache["tested"]]
    print(f"New to test: {len(todo)} (already known or tested before: {len(found) - len(todo)})")

    good = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, (c, n) in enumerate(ex.map(test, todo), 1):
            cache["tested"]["|".join(map(str, key_of(c)))] = n or 0
            if n:
                good.append((c, n))
            if i % 50 == 0:
                print(f"  tested {i}/{len(todo)}, usable so far {len(good)}")
                cache_path.write_text(json.dumps(cache), encoding="utf-8")
    cache_path.write_text(json.dumps(cache), encoding="utf-8")

    # Prefer employers with more matching openings if we have to cap.
    good.sort(key=lambda t: -t[1])
    print(f"\nUsable employers: {len(good)} of {len(todo)} tested")
    chosen = [c for c, _ in good[: a.max_add]]
    for c, n in good[:25]:
        print(f"  {c['name']:<32} {c['ats']:<10} {c.get('host') or c['slug']}  ({n} hits)")
    if len(good) > 25:
        print(f"  ... and {len(good) - 25} more")

    if not a.execute:
        print(f"\nDRY RUN. Re-run with --execute to add {len(chosen)} to companies.json")
        return 0
    for c in chosen:
        c["harvested"] = True
    data["companies"] += chosen
    Path(a.companies).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nAdded {len(chosen)} to {a.companies} (now {len(data['companies'])} employers)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
