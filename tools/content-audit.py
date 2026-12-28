#!/usr/bin/env python3
"""Content audit for F9XR Articles _posts.

Per-article metrics + issues:
  metadata (title/description length, author, dateModified, tags, image)
  structure (H1s, H2 count, heading skips, duplicate headings, FAQ, takeaways, tables, code)
  links (internal/external/self, inbound links from other posts, orphan flag)
  images (markdown/HTML img, alt missing, dimension missing on HTML)
  citations (external domains cited)
  freshness signals + AI-pattern flags (dashes, flagged vocab, contrast flips, candour)

Usage: python tools/content-audit.py [--csv PATH] [--md PATH]
Exit 0 always; prints summary.
"""
import argparse, csv, os, re, sys, statistics
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTS = os.path.join(ROOT, "_posts")

FLAG_WORDS = ["delve","tapestry","testament","beacon","realm","embark","unlock","unleash","elevate",
    "empower","foster","leverage","harness","seamless","pivotal","multifaceted","holistic","nuanced",
    "intricate","profound","remarkable","furthermore","moreover","additionally","in conclusion",
    "fast-paced","ever-evolving","game-changer","game changer","landscape","utilize","utilise","facilitate"]
# Posts that quote AI clichés as examples of what to remove, not as their own prose.
VOCAB_EXAMPLE_POSTS = {"2026-09-28-how-to-de-ai-slop-your-website.md"}
CANDOUR = ["the honest answer","honestly","let's be real","let's be honest","here's the thing",
    "the truth is","nobody talks about","nobody tells you","most guides","most articles",
    "yours may differ","your mileage may vary","grain of salt","let's face it"]

def parse_fm(raw):
    m = re.match(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n", raw, re.S)
    if not m: return {}, raw
    fm_raw = m.group(1)
    body = raw[m.end():]
    fm = {}
    key = None
    for line in fm_raw.splitlines():
        if re.match(r"^\s*-\s", line) and key:
            cur = fm.get(key)
            if isinstance(cur, str):
                fm[key] = [cur]
            elif not isinstance(cur, list):
                fm[key] = []
            fm[key].append(line.strip()[1:].strip().strip('"'))
            continue
        km = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if km:
            key = km.group(1)
            v = km.group(2).strip()
            if v.startswith("[") and v.endswith("]"):
                fm[key] = [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()]
            else:
                fm[key] = v.strip('"')
    return fm, body

def strip_md(t):
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return t

def audit():
    files = sorted(f for f in os.listdir(POSTS) if f.endswith(".md"))
    # link graph
    inbound = defaultdict(set)
    rows = []
    slug_re = re.compile(r"/articles/(\d{4})/(\d{2})/(\d{2})/([a-z0-9-]+)\.html")
    for fn in files:
        raw = open(os.path.join(POSTS, fn), encoding="utf-8-sig").read()
        fm, body = parse_fm(raw)
        # register permalinks first pass handled below; second pass builds inbound
        rows.append({"file": fn, "fm": fm, "body": body, "raw": raw})
    permalink_map = {}
    for r in rows:
        p = r["fm"].get("permalink", "")
        slug_m = re.match(r"/(\d{4})/(\d{2})/(\d{2})/(.+)\.html", p)
        if slug_m:
            slug = f"{slug_m.group(1)}-{slug_m.group(2)}-{slug_m.group(3)}-{slug_m.group(4)}"
            permalink_map[slug] = r["file"]
    results = []
    for r in rows:
        fn, fm, body, raw = r["file"], r["fm"], r["body"], r["raw"]
        text = strip_md(body)
        low = text.lower()
        words = re.findall(r"[A-Za-z0-9']+", text)
        wc = len(words)

        # Strip fenced code blocks so shell comments (# ...) are not read as headings.
        prose = re.sub(r"^```.*?^```\s*$", "", body, flags=re.M | re.S)
        heads = [(len(h[0]), h[1].strip()) for h in re.findall(r"^(#{1,6})\s+(.+)$", prose, flags=re.M)]
        h1 = [h for h in heads if h[0] == 1]
        h2 = [h for h in heads if h[0] == 2]
        h3 = [h for h in heads if h[0] == 3]
        dupes = [h for h, c in __import__("collections").Counter(x[1].lower() for x in h2).items() if c > 1]
        skips = sum(1 for i in range(1, len(heads)) if heads[i][0] > heads[i-1][0] + 1)
        stray_fm = len(re.findall(
            r"^(layout|title|description|image|date|author|permalink|tags|keywords|faq|dateModified|youtube_id|last_modified_at)\s*:",
            prose,
            flags=re.M,
        ))

        ext_links = re.findall(r"\]\((https?://(?!f9xr\.org)[^)]+)\)", prose)
        ext_links += re.findall(r'href="(https?://(?!f9xr\.org)[^"]+)"', prose)
        ext_domains = sorted(set(re.match(r"https?://([^/]+)", u).group(1) for u in ext_links if re.match(r"https?://[^/]+", u)))
        # Count both relative (/articles/...) and absolute (https://f9xr.org/articles/...) links.
        int_links = [m.groups() for m in re.finditer(r"\]\(((?:https://f9xr\.org)?/articles/[^)#]+)\)", prose)]
        int_links += [m.groups() for m in re.finditer(r'href="((?:https://f9xr\.org)?/articles/[^"#]+)"', prose)]
        # proper inbound pass done after; store outgoing
        outgoing = set()
        for link_tuple in int_links:
            u = link_tuple[0]
            if u.startswith("https://f9xr.org"): u = u[len("https://f9xr.org"):]
            outgoing.add(u)
        imgs_md = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", body)
        imgs_html = re.findall(r"<img[^>]*>", body)
        html_noalt = [i for i in imgs_html if "alt=" not in i]
        html_nodim = [i for i in imgs_html if "width=" not in i or "height=" not in i]
        md_empty_alt = [i for i in imgs_md if i.startswith("!")]  # placeholder
        tables = len(re.findall(r"^\|.+\|\s*$", body, flags=re.M)) > 2
        code = "```" in body
        faq_fm = bool(fm.get("faq"))
        faq_h = any("frequently asked" in h[1].lower() for h in heads)
        takeaways = any("key takeaways" in h[1].lower() for h in heads)
        conclusion = any("conclusion" in h[1].lower() for h in heads)

        dashes = len([d for d in re.findall(r".{0,25}(?:—|–).{0,25}", strip_md(raw))])
        flags = {w: len(re.findall(r"\b" + re.escape(w) + r"\b", low)) for w in FLAG_WORDS}
        flags_total = 0 if fn in VOCAB_EXAMPLE_POSTS else sum(flags.values())
        candour_total = sum(low.count(c) for c in CANDOUR)
        flips = len(re.findall(r"(?:isn't|is not|aren't|are not)\s+[^.!?]{1,60}[.!?]\s+(?:it|that|this)\s+(?:is|was|'s)\s", low))

        title = fm.get("title", "")
        desc = fm.get("description", "")
        tags = fm.get("tags", [])
        if isinstance(tags, str): tags = [tags]
        date_mod = bool(fm.get("dateModified"))
        img = fm.get("image", "")
        issues = []
        if wc < 800: issues.append(f"thin({wc}w)")
        if not desc: issues.append("no-description")
        elif len(desc) < 70 or len(desc) > 165: issues.append(f"desc-len({len(desc)})")
        if len(h1) > 1: issues.append(f"multi-H1({len(h1)})")
        if skips: issues.append(f"heading-skip({skips})")
        if stray_fm: issues.append(f"stray-fm({stray_fm})")
        if dupes: issues.append(f"dup-H2({len(dupes)})")
        if not (faq_fm or faq_h): issues.append("no-FAQ")
        if not takeaways: issues.append("no-takeaways")
        if not conclusion: issues.append("no-conclusion")
        if not int_links: issues.append("no-internal-links")
        if not ext_links: issues.append("no-external-citations")
        if html_noalt: issues.append(f"img-noalt({len(html_noalt)})")
        if html_nodim: issues.append(f"img-nodim({len(html_nodim)})")
        if dashes > 5: issues.append(f"dashes({dashes})")
        if flags_total >= 4: issues.append(f"ai-vocab({flags_total})")
        if candour_total >= 2: issues.append(f"candour({candour_total})")
        if flips > 2: issues.append(f"contrast-flips({flips})")
        if not date_mod: issues.append("no-dateModified")

        results.append({
            "file": fn, "words": wc, "title_len": len(title), "desc_len": len(desc),
            "author": fm.get("author", ""), "date": fm.get("date", ""), "dateModified": date_mod,
            "h1": len(h1), "h2": len(h2), "h3": len(h3), "tables": int(tables), "code": int(code),
            "faq": int(faq_fm or faq_h), "takeaways": int(takeaways), "conclusion": int(conclusion),
            "int_links": len(int_links), "ext_links": len(ext_links),
            "ext_domains": ";".join(ext_domains[:6]), "tags": len(tags),
            "img": "yes" if img else "no", "img_noalt": len(html_noalt), "img_nodim": len(html_nodim),
            "dashes": dashes, "ai_vocab": flags_total, "candour": candour_total, "flips": flips,
            "issues": ";".join(issues),
        })
        # collect outgoing permalinks for graph
        r["outgoing"] = outgoing

    # inbound graph via permalink map
    inbound = defaultdict(int)
    permalink_to_file = {}
    for r in rows:
        p = r["fm"].get("permalink", "")
        if p: permalink_to_file[p] = r["file"]
    for r in rows:
        for u in r.get("outgoing", set()):
            tgt = permalink_to_file.get(u) or permalink_to_file.get(u.replace("/articles", "", 1))
            if tgt and tgt != r["file"]:
                inbound[tgt] += 1
    for res in results:
        res["inbound"] = inbound.get(res["file"], 0)
        if res["inbound"] == 0: res["issues"] = (res["issues"] + ";" if res["issues"] else "") + "orphan"
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="content_audit.csv")
    ap.add_argument("--md", default="CONTENT_AUDIT.md")
    a = ap.parse_args()
    res = audit()
    fields = ["file","words","inbound","int_links","ext_links","h1","h2","faq","takeaways",
              "dateModified","img","img_noalt","img_nodim","dashes","ai_vocab","candour","flips",
              "desc_len","tags","author","ext_domains","issues"]
    with open(a.csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in res: w.writerow(r)

    n = len(res)
    thin = [r for r in res if "thin" in r["issues"]]
    orphans = [r for r in res if "orphan" in r["issues"]]
    nofaq = [r for r in res if "no-FAQ" in r["issues"]]
    nodm = [r for r in res if "no-dateModified" in r["issues"]]
    novocab = [r for r in res if "ai_vocab" in r and r["ai_vocab"] >= 4]
    noext = [r for r in res if "no-external-citations" in r["issues"]]
    imgbad = [r for r in res if r["img_noalt"] or r["img_nodim"]]
    dashes = [r for r in res if r["dashes"] > 5]
    wc_list = [r["words"] for r in res]

    def names(lst, k=12):
        return ", ".join(r["file"].replace(".md","") for r in sorted(lst, key=lambda x: -x["words"])[:k])

    md = []
    md.append("# F9XR Articles — Content Audit (all %d posts)\n" % n)
    md.append("*Generated by `tools/content-audit.py`. AI-pattern heuristics mirror `tools/lint-article.py`.*\n")
    md.append("## Headline numbers\n")
    md.append("- Word count: median %d, min %d, max %d" % (statistics.median(wc_list), min(wc_list), max(wc_list)))
    md.append("- Thin (<800 words): **%d**" % len(thin))
    md.append("- Orphaned (0 inbound links from other posts): **%d**" % len(orphans))
    md.append("- No FAQ block: **%d**" % len(nofaq))
    md.append("- No dateModified (freshness signal missing): **%d**" % len(nodm))
    md.append("- AI-vocabulary >=4 flag words: **%d**" % len(novocab))
    md.append("- No external citations: **%d**" % len(noext))
    md.append("- HTML images missing alt or dimensions: **%d posts**" % len(imgbad))
    md.append("- Heavy em-dash use (>5): **%d**" % len(dashes))
    md.append("\n## Worst thin-content offenders\n")
    for r in sorted(thin, key=lambda x: x["words"])[:15]:
        md.append("- %s — %d words, inbound %d" % (r["file"], r["words"], r["inbound"]))
    md.append("\n## Orphans (no inbound internal links)\n")
    for r in sorted(orphans, key=lambda x: x["words"]):
        md.append("- %s (%d words)" % (r["file"], r["words"]))
    md.append("\n## Highest AI-pattern load (vocab >=4)\n")
    for r in sorted(novocab, key=lambda x: -x["ai_vocab"])[:15]:
        md.append("- %s — vocab %d, dashes %d, flips %d, candour %d" % (r["file"], r["ai_vocab"], r["dashes"], r["flips"], r["candour"]))
    md.append("\n## Articles with HTML image problems\n")
    for r in imgbad[:15]:
        md.append("- %s — noalt %d, nodim %d" % (r["file"], r["img_noalt"], r["img_nodim"]))
    md.append("\n## No external citations\n")
    for r in noext[:15]:
        md.append("- %s" % r["file"])
    md.append("\nFull per-article data: `content_audit.csv`.\n")
    open(a.md, "w", encoding="utf-8").write("\n".join(md))

    print("posts audited:", n)
    print("thin:", len(thin), "| orphans:", len(orphans), "| no-FAQ:", len(nofaq),
          "| no-dateModified:", len(nodm), "| ai-vocab>=4:", len(novocab),
          "| no-ext-citations:", len(noext), "| img issues:", len(imgbad))
    print("wrote", a.csv, "and", a.md)

if __name__ == "__main__":
    main()
