import json
import os
from datetime import date, timedelta
from urllib.parse import urlsplit

import requests

from .project import SECRETS, read, save
from .render import checked_video

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
]
TOKEN = SECRETS / "youtube-token.json"


def youtube_login():
    client = SECRETS / "youtube-client.json"
    if os.getenv("CODESPACES") == "true":
        from .cloud_login import authorize, redirect_uri

        value = os.getenv("YOUTUBE_CLIENT_JSON")
        if not value and not client.exists():
            raise ValueError(
                f"Register this redirect URI on a Google Web application client: {redirect_uri()} "
                "Then set the YOUTUBE_CLIENT_JSON Codespaces secret or save .secrets/youtube-client.json."
            )
        config = json.loads(value) if value else read(client)
        creds = authorize(config, SCOPES)
    else:
        from google_auth_oauthlib.flow import InstalledAppFlow

        if not client.exists():
            raise ValueError(
                "Save a Google desktop OAuth client as .secrets/youtube-client.json first."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
        creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    save(TOKEN, json.loads(creds.to_json()))
    print("YouTube authorization saved.")


def google_session():
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials

    if not TOKEN.exists():
        raise ValueError("Run python -m studio youtube-login in this workspace first.")
    saved = read(TOKEN)
    creds = Credentials.from_authorized_user_info(saved, saved.get("scopes") or SCOPES)
    if not creds.valid:
        creds.refresh(Request())
        save(TOKEN, json.loads(creds.to_json()))
    return AuthorizedSession(creds)


def required(name):
    value = os.getenv(name)
    if (
        name in ("FB_PAGE_ID", "FB_PAGE_TOKEN")
        and (SECRETS / "facebook-page.json").is_file()
    ):
        creds = read(SECRETS / "facebook-page.json")
        value = (
            creds.get({"FB_PAGE_ID": "page_id", "FB_PAGE_TOKEN": "page_token"}[name])
            or value
        )
    if not value:
        raise ValueError("Set " + name + " before using this command.")
    return value


def api(response):
    response.raise_for_status()
    return response.json()


def youtube(video, meta, receipt, checkpoint, public, kids, session_file):
    client = google_session()
    size = video.stat().st_size
    offset = 0
    if receipt.get("stage") == "uploading":
        if not session_file.exists():
            raise ValueError(
                "Resume the YouTube upload from the computer that started it."
            )
        url = read(session_file)["url"]
        status = client.put(
            url,
            headers={"Content-Range": f"bytes */{size}"},
            data=b"",
            allow_redirects=False,
            timeout=30,
        )
        if status.status_code in (200, 201):
            return api(status)["id"]
        if status.status_code in (404, 410):
            raise ValueError(
                "The YouTube upload session expired. Check YouTube Studio before resetting its receipt."
            )
        if status.status_code != 308:
            status.raise_for_status()
            raise ValueError("Unexpected YouTube upload response.")
        if "Range" in status.headers:
            offset = int(status.headers["Range"].split("-")[-1]) + 1
    else:
        start = client.post(
            "https://www.googleapis.com/upload/youtube/v3/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(size),
            },
            json={
                "snippet": {
                    "title": meta["title"],
                    "description": meta["description"],
                    "categoryId": "27",
                },
                "status": {
                    "privacyStatus": "public" if public else "private",
                    "selfDeclaredMadeForKids": kids,
                },
            },
            timeout=30,
        )
        start.raise_for_status()
        url = start.headers["Location"]
        if urlsplit(url).scheme != "https" or not (
            urlsplit(url).hostname or ""
        ).endswith(".googleapis.com"):
            raise ValueError("Unexpected YouTube upload host.")
        save(session_file, {"url": url})
        checkpoint(stage="uploading")
    with video.open("rb") as stream:
        stream.seek(offset)
        response = client.put(
            url,
            data=stream,
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {offset}-{size - 1}/{size}",
            },
            allow_redirects=False,
            timeout=(10, 300),
        )
    if response.status_code == 308:
        raise ValueError(
            "YouTube has part of the file. Repeat the publish command to resume."
        )
    return api(response)["id"]


def facebook_client():
    graph = "https://graph.facebook.com/" + os.getenv("FB_GRAPH_VERSION", "v27.0")
    token = required("FB_PAGE_TOKEN")
    return graph, {"Authorization": "Bearer " + token}


def facebook(video, meta, receipt, checkpoint, public):
    if not 3 <= meta["duration"] <= 90:
        raise ValueError("Facebook Page Reels via this API must be 3 to 90 seconds.")
    page = required("FB_PAGE_ID")
    graph, headers = facebook_client()
    endpoint = f"{graph}/{page}/video_reels"
    size = video.stat().st_size
    offset = 0
    if not receipt.get("id"):
        started = api(
            requests.post(
                endpoint, headers=headers, json={"upload_phase": "start"}, timeout=30
            )
        )
        upload = started["upload_url"]
        if (
            urlsplit(upload).hostname != "rupload.facebook.com"
            or urlsplit(upload).scheme != "https"
        ):
            raise ValueError("Unexpected Facebook upload host.")
        checkpoint(
            stage="uploading", id=started["video_id"], upload_path=urlsplit(upload).path
        )
    else:
        status = api(
            requests.get(
                f"{graph}/{receipt['id']}",
                params={"fields": "status"},
                headers=headers,
                timeout=30,
            )
        )["status"]
        phase = status.get("publishing_phase", {})
        if phase.get("status") in ("completed", "complete") or phase.get(
            "publish_status"
        ) in ("published", "draft"):
            return receipt["id"]
        if phase.get("status") == "in_progress":
            raise ValueError(
                "Facebook is processing this reel. Check the same receipt again later."
            )
        if status.get("video_status") in ("expired", "error"):
            raise ValueError(
                f"Facebook reports {status['video_status']} for reel {receipt['id']}. Check the Page."
            )
        incoming = status.get("uploading_phase", {})
        offset = (
            size
            if incoming.get("status") in ("complete", "completed")
            else int(incoming.get("bytes_transfered", 0))
        )
    if receipt["stage"] == "uploading" and offset < size:
        with video.open("rb") as stream:
            stream.seek(offset)
            uploaded = api(
                requests.post(
                    "https://rupload.facebook.com" + receipt["upload_path"],
                    headers={
                        "Authorization": "OAuth " + required("FB_PAGE_TOKEN"),
                        "offset": str(offset),
                        "file_size": str(size),
                        "Content-Type": "application/octet-stream",
                    },
                    data=stream,
                    timeout=(10, 300),
                )
            )
        if not uploaded.get("success"):
            raise ValueError(
                "Facebook did not confirm the file transfer. Retry the same episode."
            )
    checkpoint(stage="finishing")
    finished = api(
        requests.post(
            endpoint,
            headers=headers,
            json={
                "upload_phase": "finish",
                "video_id": receipt["id"],
                "video_state": "PUBLISHED" if public else "DRAFT",
                "title": meta["title"],
                "description": meta["description"],
                "is_ai_generated": True,
            },
            timeout=45,
        )
    )
    if not finished.get("success"):
        raise ValueError("Facebook did not confirm submission. Retry the same episode.")
    return receipt["id"]


def publish(episode, path, platform, public, kids):
    receipts = episode.setdefault("uploads", {})
    receipt = receipts.setdefault(platform, {})
    if receipt.get("stage") == "submitted":
        print(
            f"Already submitted to {platform} ({receipt['visibility']}): {receipt['id']}. "
            "Manage visibility on the platform."
        )
        return
    video, meta = checked_video(episode)
    page_video = (
        platform == "facebook"
        and meta.get("format") == "1280x720/24fps"
        and (
            episode.get("channel", {}).get("delivery") == "video"
            or meta["duration"] > 90
        )
        and not receipt.get("upload_path")
    )
    if (
        platform == "facebook"
        and meta.get("format") == "1280x720/24fps"
        and not page_video
    ):
        from .story import facebook_copy

        video, meta = facebook_copy(video, meta)
    visibility = (
        "public" if public else ("private" if platform == "youtube" else "draft")
    )
    settings = {"visibility": visibility, "hash": meta["video_hash"], "kids": kids}
    if receipt and any(receipt.get(k) != v for k, v in settings.items()):
        raise ValueError(
            "A pending upload uses different settings or a different video. Resume the original upload."
        )
    receipt.update(settings)

    def checkpoint(**fields):
        receipt.update(fields)
        save(path, episode)

    session_file = SECRETS / (episode["id"] + "-youtube-session.json")
    if platform == "youtube":
        video_id = youtube(video, meta, receipt, checkpoint, public, kids, session_file)
    elif page_video:
        video_id = facebook_page_video(video, meta, receipt, checkpoint, public)
    else:
        video_id = facebook(video, meta, receipt, checkpoint, public)
    checkpoint(stage="submitted", id=video_id)
    if platform == "youtube":
        session_file.unlink(missing_ok=True)
    print(f"Submitted to {platform} ({visibility}): {video_id}")


def insights(episode, path, platform):
    receipt = episode.get("uploads", {}).get(platform, {})
    if receipt.get("stage") != "submitted":
        raise ValueError(
            "This episode needs a submitted upload to " + platform + " first."
        )
    today = date.today()
    if platform == "youtube":
        report = api(
            google_session().get(
                "https://youtubeanalytics.googleapis.com/v2/reports",
                params={
                    "ids": "channel==MINE",
                    "filters": "video==" + receipt["id"],
                    "startDate": str(today - timedelta(days=28)),
                    "endDate": str(today - timedelta(days=1)),
                    "metrics": "views,averageViewDuration,averageViewPercentage",
                },
                timeout=30,
            )
        )
        rows = report.get("rows", [])
        values = (
            dict(zip((c["name"] for c in report["columnHeaders"]), rows[0]))
            if rows
            else {}
        )
        period = "last 28 complete days"
    else:
        graph, headers = facebook_client()
        report = api(
            requests.get(
                f"{graph}/{receipt['id']}/video_insights",
                headers=headers,
                params={"metric": "fb_reels_total_plays,post_video_avg_time_watched"},
                timeout=30,
            )
        )
        values = {
            r["name"]: r["values"][-1]["value"]
            for r in report["data"]
            if r.get("values")
        }
        period = "lifetime (mean watch time in milliseconds)"
    if not values:
        print("No performance data is available for this episode yet.")
        return
    episode.setdefault("feedback", {})[platform] = {
        "as_of": str(today),
        "period": period,
        "metrics": values,
    }
    save(path, episode)
    print(json.dumps(episode["feedback"][platform], indent=2))


def facebook_page_video(video, meta, receipt, checkpoint, public):
    """Publish the widescreen master through Meta's Page Video API."""
    from .desk_accounts import fb_creds, graph

    creds = fb_creds()
    app = os.getenv("FB_APP_ID")
    user = creds["user_token"]
    page = creds["page_id"]
    if not (app and user and page and creds["page_token"]):
        raise ValueError(
            "Connect your Facebook Page with Facebook Login for full-length video uploads."
        )
    if receipt.get("stage") == "posting_page":
        raise ValueError(
            "Meta may already have accepted this video. Check the Page before attempting another submission."
        )
    root = graph()
    auth = {"Authorization": "OAuth " + user}
    size = video.stat().st_size
    if not receipt.get("upload_session"):
        init = api(
            requests.post(
                f"{root}/{app}/uploads",
                params={
                    "file_name": video.name,
                    "file_length": size,
                    "file_type": "video/mp4",
                },
                headers=auth,
                timeout=30,
            )
        )
        checkpoint(stage="transferring_page", upload_session=init["id"])
    session = receipt["upload_session"]
    if (
        not isinstance(session, str)
        or not session.startswith("upload:")
        or "/" in session
    ):
        raise ValueError("Meta returned an invalid file session.")
    if not receipt.get("file_handle"):
        status = api(requests.get(f"{root}/{session}", headers=auth, timeout=30))
        offset = int(status.get("file_offset", 0))
        if not 0 <= offset < size:
            raise ValueError(
                "Meta file session has expired or completed without a handle. Check your Page upload."
            )
        with video.open("rb") as stream:
            stream.seek(offset)
            answer = api(
                requests.post(
                    f"{root}/{session}",
                    data=stream,
                    headers={
                        **auth,
                        "file_offset": str(offset),
                        "Content-Type": "application/octet-stream",
                    },
                    timeout=(10, 600),
                )
            )
        checkpoint(stage="page_uploaded", file_handle=answer["h"])
    checkpoint(stage="posting_page")
    res = requests.post(
        f"https://graph-video.facebook.com/{os.getenv('FB_GRAPH_VERSION', 'v27.0')}/{page}/videos",
        headers={"Authorization": "Bearer " + creds["page_token"]},
        data={
            "title": meta["title"],
            "description": meta["description"],
            "published": "true" if public else "false",
            "fbuploader_video_file_chunk": receipt["file_handle"],
        },
        timeout=(10, 120),
    )
    if 400 <= res.status_code < 500:
        checkpoint(stage="page_uploaded")
    return api(res)["id"]
