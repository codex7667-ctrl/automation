"""Private, channel-specific RPM for completed dashboard uploads."""

from collections import defaultdict
from datetime import date, timedelta
from .project import MEMORY, read, save
from .publish import TOKEN
from .desk_accounts import MONEY

REPORT = MEMORY.parent / "desk" / "rpm.json"


def update():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    if not TOKEN.exists():
        raise ValueError("Connect YouTube and enable revenue analytics in Channels.")
    cfg = read(TOKEN)
    scopes = cfg.get("scopes", [])
    if MONEY not in scopes:
        raise ValueError("Reconnect YouTube with revenue analytics enabled.")
    client = AuthorizedSession(
        Credentials.from_authorized_user_info(cfg, scopes=scopes)
    )
    groups = defaultdict(dict)
    for p in MEMORY.glob("*.json"):
        ep = read(p)
        receipt = ep.get("uploads", {}).get("youtube", {})
        ch = ep.get("channel", {})
        if receipt.get("stage") == "submitted" and ch.get("delivery") in (
            "short",
            "video",
        ):
            groups[ch["delivery"]][receipt["id"]] = ch.get("series", "Library")
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=27)
    totals = defaultdict(lambda: [0.0, 0])
    rows = []
    for fmt, mapping in groups.items():
        ids = list(mapping)
        metric = "engagedViews" if fmt == "short" else "views"
        for i in range(0, len(ids), 100):
            res = client.get(
                "https://youtubeanalytics.googleapis.com/v2/reports",
                params={
                    "ids": "channel==MINE",
                    "startDate": str(start),
                    "endDate": str(end),
                    "dimensions": "video",
                    "metrics": "estimatedRevenue," + metric,
                    "filters": "video==" + ",".join(ids[i : i + 100]),
                    "currency": "USD",
                    "maxResults": 100,
                },
                timeout=25,
            )
            res.raise_for_status()
            data = res.json()
            for vid, revenue, views in data.get("rows", []):
                if vid in mapping and revenue is not None and views is not None:
                    group = totals[(mapping[vid], fmt)]
                    group[0] += float(revenue)
                    group[1] += int(views)
    for (category, fmt), (amount, views) in totals.items():
        if views:
            rows.append(
                {
                    "category": category,
                    "format": fmt,
                    "rpm": round(1000 * amount / views, 2),
                    "views": views,
                }
            )
    result = {"start": str(start), "end": str(end), "rows": rows}
    save(REPORT, result)
    return result
