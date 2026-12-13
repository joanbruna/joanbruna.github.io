#!/usr/bin/env python3
"""Compare _data/publications.yml with arXiv and Google Scholar.

Usage (from the repository root):
    python3 scripts/sync_publications.py            # print a report, change nothing
    python3 scripts/sync_publications.py --add-new  # also add new arXiv papers to the top of the file
    python3 scripts/sync_publications.py --no-scholar

The report lists:
  1. arXiv papers by Joan Bruna that are not in publications.yml (and not in scripts/arxiv_ignore.txt)
  2. entries marked Preprint / accepted / submitted whose arXiv comment or journal-ref mentions a venue
  3. Google Scholar entries that do not match any title in publications.yml (recent years only, unless --all)
  4. Google Scholar venues for entries still marked Preprint / accepted / submitted

arXiv is the source of truth for new papers. Google Scholar has no API and may refuse automated
requests; when it does, the script says so and goes on with arXiv alone.
Only the Python standard library and PyYAML are needed.
"""
import argparse
import datetime as dt
import difflib
import html
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PUBS = ROOT / "_data" / "publications.yml"
IGNORE = ROOT / "scripts" / "arxiv_ignore.txt"
AUTHOR = "Joan Bruna"
SCHOLAR_USER = "L4bNmsMAAAAJ"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
NS = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
VENUES = r"NeurIPS|NIPS|ICML|ICLR|COLT|STOC|FOCS|SODA|AISTATS|UAI|CVPR|ICCV|ECCV|AAAI|IJCAI|ACL|EMNLP|NAACL|TMLR|JMLR|ALT"
PENDING = re.compile(r"preprint|accepted|submitted|to appear", re.I)


def fetch(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
        except Exception as e:  # network hiccup: back off and retry
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def norm(s):
    return re.sub(r"[^a-z0-9]", "", html.unescape(s).lower())


def similar(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def load_pubs():
    return yaml.safe_load(PUBS.read_text()) or []


def load_ignore():
    if not IGNORE.exists():
        return set()
    ids = set()
    for line in IGNORE.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            ids.add(line)
    return ids


def arxiv_papers():
    """All arXiv records with Joan Bruna as an author, newest first."""
    out, start = [], 0
    q = urllib.parse.quote(f'au:"{AUTHOR}"')
    while True:
        url = (f"https://export.arxiv.org/api/query?search_query={q}"
               f"&sortBy=submittedDate&sortOrder=descending&start={start}&max_results=100")
        root = ET.fromstring(fetch(url))
        entries = root.findall("a:entry", NS)
        for e in entries:
            authors = [a.find("a:name", NS).text.strip() for a in e.findall("a:author", NS)]
            if AUTHOR not in authors:
                continue
            aid = e.find("a:id", NS).text.split("/abs/")[1]
            aid = re.sub(r"v\d+$", "", aid)
            c, j = e.find("x:comment", NS), e.find("x:journal_ref", NS)
            out.append(dict(
                arxiv=aid,
                title=" ".join(e.find("a:title", NS).text.split()),
                authors=authors,
                published=e.find("a:published", NS).text[:10],
                comment=" ".join(c.text.split()) if c is not None and c.text else "",
                journal_ref=" ".join(j.text.split()) if j is not None and j.text else "",
            ))
        if len(entries) < 100:
            return out
        start += 100
        time.sleep(3)  # arXiv asks for a 3 s pause between calls


def venue_hint(text):
    """Guess 'ICLR 2026' from 'Accepted at ICLR 2026' etc.; None if nothing confident."""
    m = re.search(rf"\b({VENUES})\s*['’]?\s*(20\d\d|\d\d)\b", text)
    if not m:
        return None
    name, year = m.group(1), m.group(2)
    name = "NeurIPS" if name == "NIPS" else name
    year = int(year) + (2000 if len(year) == 2 else 0)
    return f"{name} {year}", year


def scholar_rows():
    rows, start = [], 0
    while True:
        url = (f"https://scholar.google.com/citations?user={SCHOLAR_USER}&hl=en"
               f"&view_op=list_works&sortby=pubdate&cstart={start}&pagesize=100")
        page = fetch(url)
        if "gsc_a_tr" not in page:
            if not rows:
                raise RuntimeError("Google Scholar returned no publication rows (blocked or changed layout)")
            return rows
        found = re.findall(r'<tr class="gsc_a_tr">(.*?)</tr>', page, re.S)
        for r in found:
            ti = re.search(r'class="gsc_a_at">(.*?)</a>', r, re.S)
            gray = re.findall(r'<div class="gs_gray">(.*?)</div>', r, re.S)
            yr = re.search(r'gsc_a_h gsc_a_hc gs_ibl">(\d*)<', r)
            rows.append(dict(
                title=html.unescape(re.sub("<[^>]+>", "", ti.group(1))).strip() if ti else "",
                authors=html.unescape(re.sub("<[^>]+>", "", gray[0])).strip() if gray else "",
                venue=html.unescape(re.sub("<[^>]+>", "", gray[1])).strip() if len(gray) > 1 else "",
                year=int(yr.group(1)) if yr and yr.group(1) else None,
            ))
        if len(found) < 100:
            return rows
        start += 100
        time.sleep(4)


def yaml_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def add_entries(new):
    """Insert entries at the top of publications.yml, after the header comments."""
    text = PUBS.read_text()
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines) and (lines[i].startswith("#") or not lines[i].strip()):
        i += 1
    block = []
    for p in new:
        block.append(f"- title: {yaml_str(p['title'])}\n")
        block.append(f"  authors: {yaml_str(', '.join(p['authors']))}\n")
        block.append(f"  venue: {yaml_str(p['venue'])}\n")
        block.append(f"  year: {p['year']}\n")
        block.append(f"  arxiv: {yaml_str(p['arxiv'])}\n\n")
    PUBS.write_text("".join(lines[:i] + block + lines[i:]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--add-new", action="store_true", help="add new arXiv papers to publications.yml")
    ap.add_argument("--no-scholar", action="store_true", help="skip Google Scholar")
    ap.add_argument("--all", action="store_true", help="report unmatched Scholar items of every year")
    args = ap.parse_args()

    pubs = load_pubs()
    known_ids = {str(p.get("arxiv")) for p in pubs if p.get("arxiv")}
    ignore = load_ignore()
    this_year = dt.date.today().year

    print(f"# Publication sync report — {dt.date.today().isoformat()}\n")
    print(f"publications.yml: {len(pubs)} entries, {len(known_ids)} with arXiv ids\n")

    # 1-2. arXiv
    try:
        ax = arxiv_papers()
    except Exception as e:
        print(f"!! arXiv query failed: {e}\n")
        ax = []
    by_id = {p["arxiv"]: p for p in ax}
    new = [p for p in ax if p["arxiv"] not in known_ids and p["arxiv"] not in ignore]
    print(f"## 1. New arXiv papers ({len(new)})\n")
    for p in new:
        hint = venue_hint(p["comment"] + " " + p["journal_ref"])
        p["venue"], p["year"] = (hint if hint else ("Preprint", int(p["published"][:4])))
        print(f"- [{p['arxiv']}] {p['title']} — {', '.join(p['authors'])} ({p['published']})"
              f"\n  venue → {p['venue']}; comment: {p['comment'] or '—'}; journal-ref: {p['journal_ref'] or '—'}")
    if not new:
        print("none")
    print()

    print("## 2. Venue hints from arXiv for pending entries\n")
    n = 0
    for p in pubs:
        if not PENDING.search(str(p.get("venue", ""))) or not p.get("arxiv"):
            continue
        a = by_id.get(str(p["arxiv"]))
        if a and (a["comment"] or a["journal_ref"]):
            hint = venue_hint(a["comment"] + " " + a["journal_ref"])
            if hint or a["journal_ref"]:
                n += 1
                print(f"- {p['title']} [{p['arxiv']}] is '{p['venue']}'; arXiv says: "
                      f"comment='{a['comment']}' journal-ref='{a['journal_ref']}'")
    print("none\n" if not n else "")

    # 3-4. Google Scholar
    if not args.no_scholar:
        try:
            rows = scholar_rows()
        except Exception as e:
            rows = None
            print(f"## 3–4. Google Scholar\n\n!! skipped: {e}\n")
        if rows is not None:
            titles = [p["title"] for p in pubs]
            unmatched, venue_updates = [], []
            for r in rows:
                m = re.search(r"arXiv:(\d{4}\.\d{4,5})", r["venue"])
                match = None
                if m and m.group(1) in known_ids:
                    match = next(p for p in pubs if str(p.get("arxiv")) == m.group(1))
                else:
                    best = max(titles, key=lambda t: similar(t, r["title"])) if titles else None
                    if best and similar(best, r["title"]) >= 0.9:
                        match = next(p for p in pubs if p["title"] == best)
                if match is None:
                    if args.all or (r["year"] or 0) >= this_year - 1:
                        unmatched.append(r)
                elif (PENDING.search(str(match.get("venue", ""))) and r["venue"]
                      and not r["venue"].lower().startswith("arxiv")):
                    venue_updates.append((match, r))
            print(f"## 3. Google Scholar items not in publications.yml ({len(unmatched)}; "
                  f"{'all years' if args.all else f'{this_year - 1}+'}; {len(rows)} rows read)\n")
            for r in unmatched:
                print(f"- {r['year']} | {r['title']} | {r['authors']} | {r['venue'] or '—'}")
            print("none\n" if not unmatched else "")
            print(f"## 4. Scholar venues for pending entries ({len(venue_updates)})\n")
            for p, r in venue_updates:
                print(f"- {p['title']} is '{p['venue']}' ({p['year']}); Scholar: {r['venue']}")
            print("none\n" if not venue_updates else "")

    if args.add_new and new:
        add_entries(new)
        print(f"Added {len(new)} new arXiv paper(s) to {PUBS.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
