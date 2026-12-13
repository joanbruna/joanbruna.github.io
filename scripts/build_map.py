#!/usr/bin/env python3
"""Build the 2D research map shown on the Publications page (assets/data/pubmap.json).

Each paper is embedded with SPECTER2 (from the Semantic Scholar API: title + abstract), projected to
2D with t-SNE, and assigned to a named research theme (nearest theme centroid).

    python3 scripts/build_map.py              # fetch what is missing, place new papers, refresh citations
    python3 scripts/build_map.py --refit      # recompute the whole 2D layout (moves every dot)
    python3 scripts/build_map.py --clusters 9 # print a fresh clustering to help (re)name themes

The layout is kept stable between runs: papers already on the map keep their position, new papers are
placed at the similarity-weighted average of their nearest neighbours. Theme names and centroids live
in scripts/data/map_themes.json; papers are assigned to the closest centroid.
Needs: numpy, scikit-learn, PyYAML (pip install numpy scikit-learn pyyaml).
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
PUBS = ROOT / "_data" / "publications.yml"
CACHE = ROOT / "scripts" / "data" / "s2_cache.json"
THEMES = ROOT / "scripts" / "data" / "map_themes.json"
OUT = ROOT / "assets" / "data" / "pubmap.json"
API = "https://api.semanticscholar.org/graph/v1"


def slug(s):
    """Same as Jekyll's default `slugify` for our titles."""
    return re.sub(r"[\W_]+", "-", s.lower()).strip("-")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def http_json(url, body=None, tries=10):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                         headers={"Content-Type": "application/json", "User-Agent": "pubmap-builder"})
            return json.loads(urllib.request.urlopen(req, timeout=90).read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(min(60, 5 * 2 ** i)); continue
            if e.code == 404:
                return None
            raise
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(min(60, 5 * 2 ** i))


def save(cache):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, separators=(",", ":")))


def fetch_missing(pubs, cache):
    fields = "title,year,citationCount,embedding.specter_v2,externalIds"
    need = [p for p in pubs if slug(p["title"]) not in cache]
    by_arxiv = [p for p in need if p.get("arxiv")]
    for i in range(0, len(by_arxiv), 25):
        chunk = by_arxiv[i:i + 25]
        res = http_json(f"{API}/paper/batch?fields={fields}", {"ids": [f"ARXIV:{p['arxiv']}" for p in chunk]}) or []
        for p, r in zip(chunk, res):
            if r and (r.get("embedding") or {}).get("vector"):
                cache[slug(p["title"])] = dict(s2=r["paperId"], citations=r.get("citationCount") or 0,
                                               emb=[round(x, 4) for x in r["embedding"]["vector"]])
        save(cache)
        time.sleep(3)
    for p in need:
        if slug(p["title"]) in cache:
            continue
        q = urllib.parse.quote(p["title"])
        r = http_json(f"{API}/paper/search/match?query={q}&fields={fields},authors")
        r = (r or {}).get("data", [None])[0] if r else None
        ok = r and SequenceMatcher(None, norm(r["title"]), norm(p["title"])).ratio() > 0.85 and \
            any("Bruna" in (a.get("name") or "") for a in r.get("authors", []))
        if ok and (r.get("embedding") or {}).get("vector"):
            cache[slug(p["title"])] = dict(s2=r["paperId"], citations=r.get("citationCount") or 0,
                                           emb=[round(x, 4) for x in r["embedding"]["vector"]])
        else:
            print(f"  no embedding for: {p['title']}", file=sys.stderr)
        save(cache)
        time.sleep(3)


def refresh_citations(cache):
    ids = [(k, v["s2"]) for k, v in cache.items()]
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        res = http_json(f"{API}/paper/batch?fields=citationCount", {"ids": [s for _, s in chunk]}) or []
        for (k, _), r in zip(chunk, res):
            if r:
                cache[k]["citations"] = r.get("citationCount") or cache[k]["citations"]
        time.sleep(1.5)


def unit(X):
    return X / np.linalg.norm(X, axis=1, keepdims=True)


def tsne_layout(E):
    from sklearn.decomposition import PCA
    from sklearn.manifold import TSNE
    Z = PCA(n_components=min(30, len(E) - 1), random_state=0).fit_transform(E)
    Y = TSNE(n_components=2, perplexity=min(14, (len(E) - 1) / 3), init="pca", learning_rate="auto",
             metric="cosine", random_state=7, max_iter=3000).fit_transform(Z)
    Y -= Y.mean(0)
    return Y / np.abs(Y).max()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refit", action="store_true")
    ap.add_argument("--clusters", type=int, default=0)
    ap.add_argument("--no-network", action="store_true")
    args = ap.parse_args()

    pubs = yaml.safe_load(PUBS.read_text())
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    if not args.no_network:
        fetch_missing(pubs, cache)
        try:
            refresh_citations(cache)
        except Exception as e:  # rate limits: keep the cached counts
            print(f"  citation refresh skipped ({e}); using cached counts", file=sys.stderr)
        save(cache)

    papers = [p for p in pubs if slug(p["title"]) in cache]
    keys = [slug(p["title"]) for p in papers]
    E = unit(np.array([cache[k]["emb"] for k in keys], dtype=float))

    old = {}
    if OUT.exists() and not args.refit:
        old = {d["key"]: (d["x"], d["y"]) for d in json.loads(OUT.read_text())["papers"]}
    known = [i for i, k in enumerate(keys) if k in old]
    if args.refit or len(known) < 0.5 * len(keys):
        Y = tsne_layout(E)
    else:
        Y = np.zeros((len(keys), 2))
        for i in known:
            Y[i] = old[keys[i]]
        K = np.array(known)
        for i, k in enumerate(keys):
            if k in old:
                continue
            sim = E[K] @ E[i]
            nn = np.argsort(-sim)[:5]
            w = np.maximum(sim[nn], 0) ** 4 + 1e-9
            Y[i] = (w[:, None] * Y[K[nn]]).sum(0) / w.sum() + np.random.default_rng(len(k)).normal(0, .015, 2)
            print(f"  placed new paper: {papers[i]['title']}")

    if args.clusters:
        from sklearn.cluster import KMeans
        km = KMeans(n_clusters=args.clusters, n_init=20, random_state=0).fit(E)
        for c in range(args.clusters):
            idx = np.where(km.labels_ == c)[0]
            print(f"\n== cluster {c} ({len(idx)})")
            for i in idx:
                print("   ", papers[i]["year"], papers[i]["title"][:100])
        np.save(ROOT / "scripts" / "data" / "kmeans_centroids.npy", km.cluster_centers_)
        return

    themes = json.loads(THEMES.read_text())
    C = unit(np.array([t["centroid"] for t in themes], dtype=float))
    assign = np.argmax(E @ C.T, axis=1)

    # nudge exact duplicates (e.g. workshop and journal versions) apart
    seen = {}
    for i in range(len(Y)):
        key = (round(Y[i, 0], 3), round(Y[i, 1], 3))
        if key in seen:
            Y[i] += np.array([.02, -.02])
        seen[key] = i

    out_papers = []
    for i, p in enumerate(papers):
        url = p.get("url") or (f"https://arxiv.org/abs/{p['arxiv']}" if p.get("arxiv") else None)
        out_papers.append(dict(key=keys[i], title=p["title"], venue=p["venue"], year=p["year"],
                               note=p.get("note", ""), url=url, theme=int(assign[i]),
                               citations=cache[keys[i]]["citations"],
                               x=round(float(Y[i, 0]), 4), y=round(float(Y[i, 1]), 4)))
    out_themes = []
    for t_i, t in enumerate(themes):
        idx = np.where(assign == t_i)[0]
        if len(idx) == 0:
            continue
        lx, ly = np.median(Y[idx], axis=0)
        out_themes.append(dict(id=t_i, name=t["name"], count=int(len(idx)),
                               x=round(float(lx), 4), y=round(float(ly), 4)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(dict(themes=out_themes, papers=out_papers), ensure_ascii=False, indent=0))
    missing = len(pubs) - len(papers)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out_papers)} papers, {len(out_themes)} themes"
          + (f" ({missing} without embedding)" if missing else ""))


if __name__ == "__main__":
    main()
