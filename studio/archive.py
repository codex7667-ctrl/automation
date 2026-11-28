"""Fetch a named public-domain or CC0 historical plate from Wikimedia Commons."""

from io import BytesIO
from urllib.parse import quote, urlsplit

import requests
from PIL import Image, ImageOps

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {
    "User-Agent": "PersonalVideoStudio/1.0 (https://github.com/codex7667-ctrl/automation)"
}


def credit(title):
    return "https://commons.wikimedia.org/wiki/File:" + quote(
        title.replace(" ", "_"), safe="(),_:"
    )


def download_plate(title, path):
    with requests.Session() as session:
        session.headers.update(HEADERS)
        response = session.get(
            API,
            params={
                "action": "query",
                "format": "json",
                "uselang": "en",
                "titles": "File:" + title,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiextmetadatafilter": "LicenseShortName",
                "iiurlwidth": 1280,
            },
            timeout=(8, 35),
        )
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        records = next(iter(pages.values()), {}).get("imageinfo", [])
        if not records:
            raise ValueError("Wikimedia Commons could not find " + title)
        item = records[0]
        license_name = (
            item.get("extmetadata", {})
            .get("LicenseShortName", {})
            .get("value", "")
            .casefold()
        )
        if license_name not in {"public domain", "cc0", "cc0 1.0"}:
            raise ValueError(
                "Select a Commons plate marked Public domain or CC0: " + title
            )
        for url in dict.fromkeys(filter(None, [item.get("thumburl"), item.get("url")])):
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in {
                "upload.wikimedia.org",
                "thumb.wikimedia.org",
            }:
                continue
            with session.get(url, stream=True, timeout=(8, 75)) as media:
                if media.status_code != 200:
                    continue
                data = BytesIO()
                for chunk in media.iter_content(65536):
                    data.write(chunk)
                    if data.tell() > 32 * 1024 * 1024:
                        raise ValueError("Choose a smaller Commons plate: " + title)
                data.seek(0)
                with Image.open(data) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                    im.save(path, format="PNG")
                return
    raise ValueError("The Commons image is temporarily unavailable: " + title)
