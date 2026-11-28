import hashlib
import json
import os
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import requests
from defusedxml import ElementTree

PROPS = (
    "rocket",
    "orbit",
    "sun",
    "wave",
    "mountain",
    "satellite",
    "rover",
    "lander",
    "label",
)

ROOT = Path(__file__).resolve().parents[1]
MEMORY = (
    Path(os.getenv("STUDIO_MEMORY_DIR", ROOT / "memory")).expanduser().resolve()
    / "episodes"
)
OUTPUT = ROOT / "output"
SECRETS = ROOT / ".secrets"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, suffix=".tmp", encoding="utf-8"
    ) as temp:
        json.dump(data, temp, ensure_ascii=False, indent=2)
        temp.write("\n")
    os.replace(temp.name, path)


def episode_path(key):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,89}", key):
        raise ValueError("Use the episode ID printed by the studio.")
    return MEMORY / (key + ".json")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.words = []

    def handle_data(self, data):
        self.words.append(data)


def clean(value):
    parser = PlainText()
    parser.feed(value)
    return " ".join(" ".join(parser.words).split())


def article_notes(title, text):
    # NASA's APOD feed includes its navigation and credits around the article.
    if title.startswith("APOD:") and "Explanation:" in text:
        article = text.split("Explanation:", 1)[1]
        article = re.split(r"Tomorrow['’]s picture:", article, maxsplit=1, flags=re.I)[
            0
        ].strip()
        if len(article) >= 120:
            return article
    return text


def feed_items(url):
    response = requests.get(
        url, headers={"User-Agent": "PersonalVideoStudio/1.0"}, timeout=(8, 25)
    )
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    for item in list(root.findall(".//item")) + list(root.findall(".//{*}entry")):
        title = clean(item.findtext("{*}title", ""))
        link = item.findtext("{*}link") or ""
        if not link.strip():
            link = next(
                (
                    x.get("href", "")
                    for x in item.findall("{*}link")
                    if x.get("rel", "alternate") == "alternate"
                ),
                "",
            )
        text = max(
            (
                clean(item.findtext("{*}" + field) or "")
                for field in ("encoded", "content", "description", "summary")
            ),
            key=len,
        )
        if title and urlsplit(link).scheme in ("http", "https") and len(text) >= 120:
            yield {
                "title": title,
                "url": link.strip(),
                "notes": article_notes(title, text)[:4500],
            }


def discover(channel):
    known = {read(path)["source"]["url"] for path in MEMORY.glob("*.json")}
    errors = []
    for url in channel["feeds"]:
        try:
            for source in feed_items(url):
                if source["url"] not in known:
                    return source
        except (requests.RequestException, ValueError, ElementTree.ParseError) as exc:
            errors.append(f"{url}: {type(exc).__name__}")
    raise ValueError(
        "No unused feed item with source notes. Add a feed or use --source. "
        + " ".join(errors)
    )


def new_episode(source, channel):
    for field in ("title", "url", "notes"):
        if not isinstance(source.get(field), str) or not source[field].strip():
            raise ValueError(f"Source needs a nonempty {field}.")
    if (
        urlsplit(source["url"]).scheme not in ("http", "https")
        or len(source["notes"]) < 80
    ):
        raise ValueError(
            "Provide a source URL and at least 80 characters of factual notes."
        )
    slug = (
        re.sub(r"[^a-z0-9]+", "-", source["title"].lower()).strip("-")[:55] or "episode"
    )
    digest = hashlib.sha256(source["url"].encode()).hexdigest()[:8]
    earlier = [
        read(p) for p in sorted(MEMORY.glob("*.json"), key=lambda p: p.stat().st_mtime)
    ]
    history = [
        {
            "title": x.get("plan", {}).get("title", x["source"]["title"]),
            "feedback": x.get("feedback"),
        }
        for x in earlier[-12:]
    ]
    return {
        "id": f"{slug}-{digest}",
        "channel": channel,
        "source": source,
        "history": history,
        "scenes": [],
        "writers": [],
    }
