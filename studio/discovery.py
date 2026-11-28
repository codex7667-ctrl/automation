"""Source-backed research suggestions. Pageviews measure readership, never earnings."""

import hashlib
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

import requests
from defusedxml import ElementTree

from .project import MEMORY, clean, read, save

CACHE = MEMORY.parent / "desk" / "topics.json"
HEADERS = {
    "User-Agent": "SmallSkyVideoStudio/1.0 (https://github.com/codex7667-ctrl/automation)"
}
CATEGORIES = ["World affairs", "World history", "Indian history", "Culture", "Religion"]
# The second field is a discovery query for other articles in the same subject.
SEEDS = {
    "World history": (
        "Silk Road",
        "history of trade routes",
        "How trade travelled the Silk Road",
    ),
    "Indian history": (
        "Hampi",
        "history of medieval India architecture",
        "Inside Hampi, the capital of Vijayanagara",
    ),
    "Culture": (
        "Taj Mahal",
        "Indian cultural heritage architecture",
        "How the Taj Mahal was built",
    ),
    "Religion": (
        "Sanchi",
        "Buddhist pilgrimage sites in India",
        "What the gateways at Sanchi tell us",
    ),
}
MORE = {
    "World history": ["Printing press", "Hanseatic League"],
    "Indian history": ["Chola dynasty", "Dholavira"],
    "Culture": ["Jaipur", "Ajanta Caves"],
    "Religion": ["Golden Temple", "Bodh Gaya"],
}
WIKI = "https://en.wikipedia.org/w/api.php"


def get(url, **kw):
    r = requests.get(url, headers=HEADERS, timeout=(4, 9), **kw)
    r.raise_for_status()
    return r


def candidate(category, title, url, notes, source, article="", published=None):
    return dict(
        id=hashlib.sha256(url.encode()).hexdigest()[:16],
        category=category,
        title=title,
        url=url,
        notes=notes,
        source=source,
        article=article,
        published=published,
        views=None,
        growth=None,
    )


def wiki(category):
    first, query, angle = SEEDS[category]
    names = [first, *MORE[category]]
    try:
        hits = get(
            WIKI,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": 8,
                "format": "json",
            },
        ).json()["query"]["search"]
        if hits:
            names.append(hits[date.today().toordinal() % len(hits)]["title"])
    except (requests.RequestException, KeyError, ValueError):
        pass
    result = []
    for requested in dict.fromkeys(names):
        try:
            payload = get(
                WIKI,
                params={
                    "action": "query",
                    "titles": requested,
                    "prop": "extracts|info",
                    "inprop": "url",
                    "explaintext": 1,
                    "redirects": 1,
                    "format": "json",
                },
            ).json()
            p = next(iter(payload["query"]["pages"].values()))
            notes = p.get("extract", "").strip()
            name = p["title"]
            if len(notes) >= 120:
                result.append(
                    candidate(
                        category,
                        angle if requested == first else name,
                        p["fullurl"],
                        notes[:10500],
                        "Wikipedia",
                        name,
                    )
                )
        except (requests.RequestException, KeyError, ValueError, StopIteration):
            continue
    return result


def news(feed):
    rows = []
    for item in ElementTree.fromstring(get(feed).content).findall(".//item"):
        try:
            when = parsedate_to_datetime(item.findtext("pubDate", "")).date()
        except (ValueError, TypeError):
            continue
        title = clean(item.findtext("title", ""))
        notes = clean(item.findtext("description", ""))
        url = item.findtext("link", "")
        if (
            urlsplit(url).hostname
            not in ("www.bbc.com", "www.bbc.co.uk", "www.theguardian.com")
            or not title
            or len(notes) < 40
            or not 0 <= (date.today() - when).days <= 14
        ):
            continue
        rows.append(
            candidate(
                "World affairs",
                title,
                url,
                notes,
                "BBC News" if "bbc." in urlsplit(url).hostname else "The Guardian",
                published=when.isoformat(),
            )
        )
        if len(rows) >= 8:
            break
    return rows


def enrich(item):
    if item["article"]:
        end = date.today() - timedelta(days=2)
        start = end - timedelta(days=13)
        page = quote(item["article"].replace(" ", "_"), safe="")
        url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user/{page}/daily/{start:%Y%m%d}/{end:%Y%m%d}"
        try:
            daily = [r["views"] for r in get(url).json()["items"]]
            if len(daily) == 14:
                prev, now = sum(daily[:7]), sum(daily[7:])
                item.update(
                    views=now, growth=round((now - prev) * 100 / prev) if prev else None
                )
        except (requests.RequestException, KeyError, ValueError):
            pass
    return score(item)


def score(item):
    text = (item["title"] + " " + item["notes"][:750]).lower()
    matches = [
        g
        for g, words in {
            "Travel": [
                "tourism",
                "heritage",
                "pilgrimage",
                "architecture",
                "temple",
                "monument",
                "mausoleum",
                "fortress",
                "garden",
            ],
            "Business": [
                "trade",
                "banking",
                "financial services",
                "economy",
                "market",
                "shipping",
                "industry",
                "business",
            ],
            "Technology": [
                "technology",
                "engineering",
                "artificial intelligence",
                "energy",
                "printing",
            ],
        }.items()
        if any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in words)
    ]
    reasons = matches or ["Education"]
    reach = min(27, round(6 * math.log10(1 + (item["views"] or 0))))
    freshness = (
        max(0, 20 - (date.today() - date.fromisoformat(item["published"])).days * 2)
        if item["published"]
        else 8
    )
    item.update(
        fit=reasons,
        score=min(
            99,
            20
            + min(25, 6 + len(matches) * 8)
            + reach
            + freshness
            + min(10, max(0, (item["growth"] or 0) // 8))
            + min(8, len(item["notes"]) // 450),
        ),
    )
    return item


def catalog():
    return (
        read(CACHE)
        if CACHE.exists()
        else {"items": [], "updated": None, "warnings": []}
    )


def refresh():
    previous = catalog()
    records = {}
    warnings = []
    successful = set()
    feeds = [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://feeds.bbci.co.uk/news/business/rss.xml",
        "https://www.theguardian.com/world/rss",
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [(c, pool.submit(wiki, c)) for c in SEEDS] + [
            ("World affairs", pool.submit(news, u)) for u in feeds
        ]
        for category, future in jobs:
            try:
                items = future.result()
                successful.update([category] if items else [])
                for item in items:
                    records[item["id"]] = item
            except (
                requests.RequestException,
                KeyError,
                ValueError,
                ElementTree.ParseError,
            ):
                pass
        rows = list(pool.map(enrich, records.values()))
    for cat in CATEGORIES:
        if cat not in successful:
            warnings.append(cat + " sources unavailable")
            rows.extend(
                x
                for x in previous["items"]
                if x["category"] == cat
                and (
                    not x["published"]
                    or (date.today() - date.fromisoformat(x["published"])).days <= 14
                )
            )
    snap = {
        "items": sorted(rows, key=lambda x: -x["score"]),
        "updated": datetime.now(timezone.utc).isoformat(),
        "warnings": warnings,
    }
    save(CACHE, snap)
    return snap


def source_notes(item):
    """Enrich short news-feed summaries with the cited publisher's article body."""
    from html.parser import HTMLParser
    from urllib.parse import urljoin

    if item["category"] != "World affairs":
        return item["notes"]

    class Article(HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth = 0
            self.para = None
            self.parts = []

        def handle_starttag(self, tag, attrs):
            if tag in ("main", "article"):
                self.depth += 1
            if tag == "p" and self.depth:
                self.para = []

        def handle_data(self, text):
            if self.para is not None:
                self.para.append(text)

        def handle_endtag(self, tag):
            if tag == "p" and self.para is not None:
                line = " ".join("".join(self.para).split())
                self.para = None
                if len(line) > 55 and line not in self.parts:
                    self.parts.append(line)
            if tag in ("main", "article"):
                self.depth = max(0, self.depth - 1)

    url = item["url"]
    parser = Article()
    for _ in range(4):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in (
            "www.bbc.com",
            "www.bbc.co.uk",
            "www.theguardian.com",
        ):
            break
        response = requests.get(
            url, headers=HEADERS, allow_redirects=False, timeout=(4, 12)
        )
        if response.is_redirect:
            url = urljoin(url, response.headers["Location"])
            continue
        response.raise_for_status()
        parser.feed(response.text[:2500000])
        break
    notes = " ".join([item["notes"], *parser.parts])[:6500]
    return notes
