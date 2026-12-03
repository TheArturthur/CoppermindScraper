"""Crawl the Coppermind wiki and write one Obsidian markdown file per article.

Starting at the `Cosmere` page, every article link found is queued and crawled
until the queue is empty. Coppermind sits behind a Cloudflare challenge, so
pages are fetched through a FlareSolverr instance (see README).

Usage:
    python CosmereWiki.py [--lang es|en] [--out Cosmere] [--workers 2]
                          [--max-pages N] [--resume]
"""

import argparse
import json
import os
import re
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from os.path import basename, exists, join
from urllib.parse import unquote, urlparse

import requests
from bs4 import BeautifulSoup, Tag as bs_tag

WIKIS = {
    "es": "https://es.coppermind.net",
    "en": "https://coppermind.net",
}
START_PAGE = "/wiki/Cosmere"
FLARESOLVERR_URL = os.environ.get("FLARESOLVERR_URL", "http://localhost:8191/v1")
USER_AGENT = "CoppermindScraper (github.com/TheArturthur/CoppermindScraper)"
# Section headings where the article body ends (notes and references follow).
END_SECTIONS = {"Notes", "Notas"}

BASE_URL = WIKIS["es"]
OUT_DIR = "Cosmere"
ATTACHMENTS = "attachments"

done = False
wiki_queue = deque()
seen = set()  # page paths ("/wiki/X") already queued or crawled


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------


class ChallengeError(Exception):
    pass


class Fetcher:
    """Fetches wiki HTML through FlareSolverr, one browser session per worker."""

    def __init__(self, workers):
        self.sessions = [f"coppermind-{os.getpid()}-{i}" for i in range(workers)]
        for session in self.sessions:
            self._call({"cmd": "sessions.create", "session": session})

    def _call(self, payload, timeout=120):
        resp = requests.post(FLARESOLVERR_URL, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "ok":
            raise RuntimeError(f"FlareSolverr: {data.get('message')}")
        return data

    def get(self, url, worker=0, retries=3):
        for attempt in range(1, retries + 1):
            try:
                data = self._call(
                    {
                        "cmd": "request.get",
                        "url": url,
                        "session": self.sessions[worker],
                        "maxTimeout": 60000,
                    }
                )
                solution = data["solution"]
                html = solution.get("response", "")
                if "<title>Just a moment...</title>" in html:
                    raise ChallengeError(url)
                return solution.get("status"), solution.get("url", url), html
            except Exception as error:  # pylint: disable=broad-except
                if attempt == retries:
                    raise
                print(f"  retry {attempt} for {url}: {error}")
                time.sleep(5 * attempt)
        return None

    def close(self):
        for session in self.sessions:
            try:
                self._call({"cmd": "sessions.destroy", "session": session}, timeout=30)
            except Exception:  # pylint: disable=broad-except
                pass


def check_flaresolverr():
    try:
        requests.get(FLARESOLVERR_URL.rsplit("/v1", 1)[0], timeout=5)
    except requests.RequestException:
        sys.exit(
            f"FlareSolverr is not reachable at {FLARESOLVERR_URL}. "
            "Coppermind blocks plain requests with a Cloudflare challenge; "
            "start FlareSolverr or set FLARESOLVERR_URL."
        )


# --------------------------------------------------------------------------
# HTML -> markdown
# --------------------------------------------------------------------------


def classes(element):
    return element.get("class") or [] if isinstance(element, bs_tag) else []


def table_to_markdown(table):
    rows = []
    for row in table.find_all("tr"):
        if row.find("table"):
            continue
        cells = [c for c in row.children if getattr(c, "name", None) in ("th", "td")]
        if cells:
            rows.append([element_to_markdown(c).replace("\n", " ").strip() for c in cells])
    if not rows:
        return ""

    width = max(len(r) for r in rows)
    lines = ["|" + "|".join(r + [""] * (width - len(r))) + "|" for r in rows]
    lines.insert(1, "|" + "-|" * width)
    return "\n" + "\n".join(lines) + "\n\n"


def html_to_markdown(element):
    markdown = ""
    if done:
        return ""

    for child in element:
        if done:
            return markdown
        if "thumbcaption" in classes(child) and re.match(
            r".*!\[\[attachments/[^\]|]+\]\]\s*$", markdown, re.S
        ):
            caption = element_to_markdown(child).replace("\n", " ").strip()
            markdown = markdown.rstrip()[:-2] + f"|{caption}]] "
        else:
            markdown += element_to_markdown(child)

    return markdown


def __download_image__(img):
    src = img.get("src", "")
    if src.startswith("//"):
        src = "https:" + src
    elif src.startswith("/"):
        src = BASE_URL + src
    name = unquote(basename(urlparse(src).path)).replace(":", "-")
    path = join(OUT_DIR, ATTACHMENTS, name)
    if not exists(path):
        try:
            resp = requests.get(src, headers={"User-Agent": USER_AGENT}, timeout=30)
            resp.raise_for_status()
            with open(path, "wb") as f:
                f.write(resp.content)
        except requests.RequestException as error:
            print(f"  image failed {src}: {error}")
            return None
    return name


def __element_a_to_markdown__(element):
    css = classes(element)
    if "external" in css or "extiw" in css:
        return element.text
    img = element.find("img")
    if img is not None and ("image" in css or "mw-file-description" in css):
        name = __download_image__(img)
        return f"![[{ATTACHMENTS}/{name}]] " if name else ""
    return link_to_markdown(element)


def __headline__(element):
    headline = element.find(class_="mw-headline")
    return (headline or element).get_text().strip()


def __element_h2_to_markdown__(element):
    global done
    if __headline__(element) in END_SECTIONS:
        done = True
        return ""
    return "\n## " + __headline__(element) + "\n"


def __element_span_to_markdown__(element):
    if "mw-editsection" in classes(element):
        return ""
    return html_to_markdown(element)


def __element_div_to_markdown__(element):
    css = classes(element)
    if (
        {"magnify", "attribution", "navaid", "navbar", "toc"} & set(css)
        or "mw-references-wrap" in css
        or ("notice" in css and "quality" in css)
    ):
        return ""
    if element.get("id") == "spoilers":
        return f"> [!warning] {html_to_markdown(element)}\n"
    if "notice-main-text" in css and element.parent.get("id") != "spoilers":
        return f"> [!info] {html_to_markdown(element)}\n"
    return html_to_markdown(element)


def __element_blockquote_to_markdown__(element):
    paragraph = element.p or element
    blockquote = ">" + html_to_markdown(paragraph).replace("\n", " ").strip() + "\n"
    attribution = element.find(class_="attribution") or (
        element.contents[1] if len(element.contents) > 1 else None
    )
    if attribution is not None and attribution is not paragraph:
        text = attribution.get_text().replace("—", "").strip()
        if text:
            blockquote += ">\\- " + text + "\n"
    return "\n" + blockquote + "\n"


def element_to_markdown(element):
    match element.name:
        case None:
            return element.text
        case "b" | "th" | "strong":
            return f"**{html_to_markdown(element)}**"
        case "em" | "i":
            return f"*{html_to_markdown(element)}*"
        case "p":
            return html_to_markdown(element).strip() + "\n\n"
        case "li":
            return "- " + html_to_markdown(element).strip() + "\n"
        case "ul" | "ol" | "dl":
            return html_to_markdown(element) + "\n"
        case "td" | "dd" | "dt" | "center" | "small" | "sup" | "big":
            return html_to_markdown(element)
        case "br":
            return "\n"
        case "h3":
            return "\n### " + __headline__(element) + "\n"
        case "h4":
            return "\n#### " + __headline__(element) + "\n"
        case "table":
            return table_to_markdown(element)
        case "a":
            return __element_a_to_markdown__(element)
        case "h2":
            return __element_h2_to_markdown__(element)
        case "span":
            return __element_span_to_markdown__(element)
        case "div":
            return __element_div_to_markdown__(element)
        case "blockquote":
            return __element_blockquote_to_markdown__(element)
        case _:
            return ""


def page_path(ref):
    """'/wiki/Kal%C3%A1din#Historia' -> '/wiki/Kaládin' (None if not an article)."""
    if not ref or not ref.startswith("/wiki/"):
        return None
    path = unquote(ref.split("#", 1)[0].split("?", 1)[0])
    name = path[len("/wiki/") :]
    if not name or ":" in name or "/" in name:
        return None
    return path


def path_title(path):
    return path[len("/wiki/") :].replace("_", " ")


def __parse_wiki_links__(parent, text, path):
    if path not in seen:
        seen.add(path)
        wiki_queue.append(path)

    title = path_title(path)
    in_caption = "thumbcaption" in classes(parent) or "thumbcaption" in classes(
        parent.parent
    )
    if in_caption:
        # Inside an image caption, a [[link]] would close the ![[image|caption]] embed.
        return f"<<{title}\\|{text}>>"
    if text == title:
        return f"[[{title}]]"
    return f"[[{title}\\|{text}]]"


def link_to_markdown(a):
    ref = a.get("href") or ""

    if ref.startswith("#"):
        return a.text  # in-page anchor (table of contents, footnotes)

    path = page_path(ref)
    if path is None or "new" in classes(a):  # red links and namespaced pages
        return a.text

    return __parse_wiki_links__(a.parent, a.text, path)


# --------------------------------------------------------------------------
# Crawl
# --------------------------------------------------------------------------


def safe_filename(title):
    return re.sub(r'[\\/:*?"<>|]', "-", title)


def write_page(title, url, aliases, body):
    front = ["---", f"url: {json.dumps(url, ensure_ascii=False)}"]
    if aliases:
        front.append("aliases:")
        front += [f"  - {json.dumps(alias, ensure_ascii=False)}" for alias in sorted(aliases)]
    front.append("---\n")
    with open(join(OUT_DIR, safe_filename(title) + ".md"), "w", encoding="utf-8") as f:
        f.write("\n".join(front) + body)


def parse_page(html, requested_path):
    """Returns (title, url, markdown) or None when the page is not an article."""
    global done
    doc = BeautifulSoup(html, "html.parser")
    heading = doc.find(id="firstHeading")
    content = doc.find(class_="mw-parser-output")
    if heading is None or content is None:
        return None
    title = heading.get_text().strip()
    if ":" in title or "/" in title:
        return None

    canonical = doc.find("link", rel="canonical")
    url = canonical["href"] if canonical else BASE_URL + requested_path

    done = False
    markdown = html_to_markdown(content)
    done = False
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip() + "\n"
    return title, url, markdown


def load_state(state_file):
    with open(state_file, encoding="utf-8") as f:
        state = json.load(f)
    wiki_queue.extend(state["queue"])
    seen.update(state["seen"])
    return state["pages"], {k: set(v) for k, v in state["aliases"].items()}


def save_state(state_file, pages, aliases):
    tmp = state_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(
            {
                "base_url": BASE_URL,
                "queue": list(wiki_queue),
                "seen": sorted(seen),
                "pages": pages,
                "aliases": {k: sorted(v) for k, v in aliases.items()},
            },
            f,
            ensure_ascii=False,
        )
    os.replace(tmp, state_file)


def main():
    global BASE_URL, OUT_DIR
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--lang", choices=WIKIS, default="es")
    parser.add_argument("--out", default="Cosmere")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-pages", type=int, default=0, help="stop after N articles (testing)")
    parser.add_argument("--resume", action="store_true", help="continue an interrupted crawl")
    args = parser.parse_args()

    BASE_URL = WIKIS[args.lang]
    OUT_DIR = args.out
    os.makedirs(join(OUT_DIR, ATTACHMENTS), exist_ok=True)
    state_file = join(OUT_DIR, ".crawl-state.json")

    pages = {}  # title -> url
    aliases = {}  # title -> set of redirect titles
    if args.resume and exists(state_file):
        pages, aliases = load_state(state_file)
        print(f"Resuming: {len(pages)} done, {len(wiki_queue)} queued")
    else:
        seen.add(START_PAGE)
        wiki_queue.append(START_PAGE)

    check_flaresolverr()
    fetcher = Fetcher(args.workers)
    start = time.time()
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            while wiki_queue:
                batch = [wiki_queue.popleft() for _ in range(min(args.workers, len(wiki_queue)))]
                futures = [
                    pool.submit(fetcher.get, BASE_URL + path, i) for i, path in enumerate(batch)
                ]
                for path, future in zip(batch, futures):
                    try:
                        status, _, html = future.result()
                    except Exception as error:  # pylint: disable=broad-except
                        print(f"FAILED {path}: {error}")
                        continue
                    parsed = parse_page(html, path) if status == 200 else None
                    if parsed is None:
                        continue
                    title, url, markdown = parsed
                    requested = path_title(path)
                    if requested != title:  # reached through a redirect
                        aliases.setdefault(title, set()).add(requested)
                    if title in pages:
                        continue
                    pages[title] = url
                    write_page(title, url, aliases.get(title), markdown)
                    elapsed = round(time.time() - start)
                    print(
                        f"[{len(pages)} done | {len(wiki_queue)} queued | {elapsed}s] {title}"
                    )

                if len(pages) % 50 < args.workers:
                    save_state(state_file, pages, aliases)
                if args.max_pages and len(pages) >= args.max_pages:
                    print(f"Stopping at --max-pages {args.max_pages}")
                    break
    finally:
        fetcher.close()
        save_state(state_file, pages, aliases)

    # Redirect titles become Obsidian aliases so [[Redirect]] links resolve.
    for title, names in aliases.items():
        path = join(OUT_DIR, safe_filename(title) + ".md")
        if title in pages and exists(path):
            with open(path, encoding="utf-8") as f:
                body = f.read().split("---\n", 2)[-1]
            write_page(title, pages[title], names, body)

    if not wiki_queue:
        # Full crawl finished: drop pages that no longer exist on the wiki.
        written = {safe_filename(t) + ".md" for t in pages}
        stale = [f for f in os.listdir(OUT_DIR) if f.endswith(".md") and f not in written]
        for name in stale:
            os.remove(join(OUT_DIR, name))
        os.remove(state_file)
        print(f"Crawl complete: {len(pages)} pages, {len(stale)} stale pages removed")
    else:
        print(f"Crawl paused: {len(pages)} pages, {len(wiki_queue)} queued (use --resume)")


if __name__ == "__main__":
    main()
