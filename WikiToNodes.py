"""Build the graph data for NodeGraphCoppermind from the Obsidian pages.

Reads every markdown page written by CosmereWiki.py, turns each page into a
node and each [[wiki link]] between two crawled pages into a link, and writes
NodeGraphCoppermind/src/nodesData.json and linksData.json. No network needed.

Usage:
    python WikiToNodes.py [--pages Cosmere] [--out NodeGraphCoppermind/src]
"""

import argparse
import json
import os
import re
from os.path import join

# Tag ids are what the React app colours and filters by; keep them in English.
# Each group lists the keywords (English and Spanish) that point to that tag.
TAG_GROUPS = [
    ["stormlight archive", "roshar", "archivo de las tormentas"],
    ["alcatraz"],
    ["mistborn", "scadrial", "scadrian", "nacidos de la bruma", "scadriano"],
    ["mistborn era 1"],
    ["mistborn era 2"],
    ["elantris"],
    ["rithmatist", "rithmatista"],
    ["reckoners"],
    ["legion", "legión"],
    ["emperor's soul", "alma del emperador"],
    ["warbreaker", "nalthis", "aliento de los dioses"],
    ["white sand", "taldain", "arena blanca"],
    ["first of the sun", "sixth of the dusk", "primero del sol", "sexto del ocaso"],
    ["threnody", "trenodia"],
    ["cosmere"],
    # "Escuadrón" (Skyward's Spanish title) is skipped: it also means any squad.
    ["skyward", "cytoverse", "citoverso"],
    ["brandon sanderson"],
    ["dark one"],
]

# [[Target]], [[Target\|text]], [[Target|text]] and caption links <<Target\|text>>
LINK_RE = re.compile(r"(?:\[\[|<<)([^\]\[|\\>]+?)(?:\\?\|[^\]>]*)?(?:\]\]|>>)")


def parse_page(path):
    """Returns (front matter dict, body) for one markdown page."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    front = {"aliases": []}
    if text.startswith("---\n"):
        header, _, text = text[4:].partition("\n---\n")
        key = None
        for line in header.splitlines():
            if line.startswith("  - ") and key == "aliases":
                front["aliases"].append(json.loads(line[4:]))
            elif ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                if value.strip():
                    front[key] = json.loads(value.strip())
    else:  # pages from the old scraper end with their URL instead
        last = text.rstrip().rsplit("\n", 1)[-1]
        if last.startswith("http"):
            front["url"] = last
    return front, text


def find_book_tags(text):
    text = text.lower()
    page_tags = []
    tag_count = 0
    main_tag = ""

    for group in TAG_GROUPS:
        group_count = 0
        for keyword in group:
            if keyword in text:
                if group[0] not in page_tags:
                    page_tags.append(group[0])
                group_count += text.count(keyword)
                if group_count > tag_count:
                    main_tag = group[0]
                    tag_count = group_count

    return {"mainTag": main_tag, "bookTags": page_tags}


def build_graph(pages_dir):
    pages = {}  # title -> (url, body)
    resolve = {}  # link target (title or alias, lowercased) -> title

    for name in sorted(os.listdir(pages_dir)):
        if not name.endswith(".md"):
            continue
        title = name[:-3]
        front, body = parse_page(join(pages_dir, name))
        pages[title] = (front.get("url", ""), body)
        resolve[title.lower()] = title
        for alias in front["aliases"]:
            resolve.setdefault(alias.lower(), title)

    nodes = []
    links = []
    seen_links = set()
    for title, (url, body) in pages.items():
        val = 0
        for match in LINK_RE.finditer(body):
            target = resolve.get(match.group(1).strip().lower())
            if target is None or target == title or target.startswith("attachments/"):
                continue
            val += 1
            key = frozenset((title, target))
            if key not in seen_links:
                seen_links.add(key)
                links.append({"source": title, "target": target})
        nodes.append(
            {"id": title, "name": title, "val": val, "url": url, "tags": find_book_tags(body)}
        )

    return nodes, links


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--pages", default="Cosmere")
    parser.add_argument("--out", default="NodeGraphCoppermind/src")
    args = parser.parse_args()

    nodes, links = build_graph(args.pages)
    if not nodes:
        raise SystemExit(f"No pages found in {args.pages}; run CosmereWiki.py first.")

    with open(join(args.out, "nodesData.json"), "w", encoding="utf-8") as f:
        json.dump(nodes, f, indent=4, ensure_ascii=False)
    with open(join(args.out, "linksData.json"), "w", encoding="utf-8") as f:
        json.dump(links, f, indent=4, ensure_ascii=False)

    print(f"{len(nodes)} nodes and {len(links)} links written to {args.out}")


if __name__ == "__main__":
    main()
