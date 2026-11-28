"""Browser-based account linking for the private studio. Tokens remain in .secrets."""

import json
import os
import secrets
import time
from threading import Lock
from urllib.parse import urlencode

import requests
from flask import Blueprint, redirect, request, session
from google_auth_oauthlib.flow import Flow
from oauthlib.oauth2 import OAuth2Error

from .project import SECRETS, read, save
from .publish import SCOPES, TOKEN

accounts = Blueprint("accounts", __name__)
FB = SECRETS / "facebook-page.json"
GOOGLE = SECRETS / "youtube-client.json"
MONEY = "https://www.googleapis.com/auth/yt-analytics-monetary.readonly"
flows = {}
lock = Lock()


def base():
    name = os.getenv("CODESPACE_NAME")
    if name:
        return (
            "https://"
            + name
            + "-"
            + os.getenv("STUDIO_DESK_PORT", "8787")
            + "."
            + os.getenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
        )
    return "http://127.0.0.1:" + os.getenv("STUDIO_DESK_PORT", "8787")


def graph():
    return "https://graph.facebook.com/" + os.getenv("FB_GRAPH_VERSION", "v27.0")


def fb_creds():
    saved = read(FB) if FB.exists() else {}
    return {
        "page_id": saved.get("page_id") or os.getenv("FB_PAGE_ID", ""),
        "page_token": saved.get("page_token") or os.getenv("FB_PAGE_TOKEN", ""),
        "user_token": saved.get("user_token") or os.getenv("FB_USER_TOKEN", ""),
        "name": saved.get("name", ""),
    }


def status():
    fb = fb_creds()
    yt = read(TOKEN) if TOKEN.exists() else {}
    expiry = yt.get("expiry", "")
    return {
        "youtube": {
            "configured": bool(os.getenv("YOUTUBE_CLIENT_JSON") or GOOGLE.exists()),
            "connected": bool(yt.get("refresh_token") or yt.get("token")),
            "callback": base() + "/auth/youtube/callback",
            "name": "YouTube channel",
            "revenue": MONEY in yt.get("scopes", []),
            "expiry": expiry,
        },
        "facebook": {
            "configured": bool(os.getenv("FB_APP_ID") and os.getenv("FB_APP_SECRET")),
            "connected": bool(fb["page_id"] and fb["page_token"]),
            "callback": base() + "/auth/facebook/callback",
            "name": fb["name"] or "Facebook Page",
            "long_video": bool(os.getenv("FB_APP_ID") and fb["user_token"]),
        },
    }


def remember(key, value):
    with lock:
        for k in list(flows):
            if flows[k][0] < time.time():
                flows.pop(k)
        flows[key] = (time.time() + 600, value)


def pending(key, remove=True):
    with lock:
        item = flows.pop(key, None) if remove else flows.get(key)
    if not item or item[0] < time.time():
        raise ValueError("Connection expired. Start again from Channels.")
    return item[1]


def start(platform, financial=False):
    settings = status().get(platform)
    if not settings or not settings["configured"]:
        raise ValueError(
            "Add the app credentials shown under Channels, then restart the dashboard."
        )
    state = secrets.token_urlsafe(32)
    session[platform + "_state"] = state
    callback = settings["callback"]
    if platform == "youtube":
        env = os.getenv("YOUTUBE_CLIENT_JSON")
        config = json.loads(env) if env else read(GOOGLE)
        if "web" not in config:
            raise ValueError("Use a Google OAuth Web application client.")
        flow = Flow.from_client_config(
            config,
            scopes=[*SCOPES, *([MONEY] if financial else [])],
            state=state,
            redirect_uri=callback,
            autogenerate_code_verifier=True,
        )
        url, _ = flow.authorization_url(access_type="offline", prompt="consent")
        remember(state, flow)
    else:
        url = (
            "https://www.facebook.com/"
            + os.getenv("FB_GRAPH_VERSION", "v27.0")
            + "/dialog/oauth?"
            + urlencode(
                {
                    "client_id": os.environ["FB_APP_ID"],
                    "redirect_uri": callback,
                    "state": state,
                    "scope": "pages_show_list,pages_read_engagement,pages_manage_posts",
                    "response_type": "code",
                }
            )
        )
        remember(state, platform)
    return url


@accounts.get("/auth/<platform>/callback")
def callback(platform):
    if platform not in ("youtube", "facebook"):
        return "Unknown channel", 404
    state = request.args.get("state", "")
    expected = session.pop(platform + "_state", None)
    if not expected or not secrets.compare_digest(state, expected):
        return "Connection state expired. Return to Channels.", 400
    try:
        saved = pending(state)
        code = request.args.get("code")
        if not code:
            raise ValueError("Authorization was declined.")
        if platform == "youtube":
            saved.fetch_token(code=code, timeout=30)
            save(TOKEN, json.loads(saved.credentials.to_json()))
        else:
            config = {
                "client_id": os.environ["FB_APP_ID"],
                "client_secret": os.environ["FB_APP_SECRET"],
            }

            def exchange(params):
                r = requests.get(
                    graph() + "/oauth/access_token",
                    params={**config, **params},
                    timeout=20,
                )
                r.raise_for_status()
                return r.json()["access_token"]

            user = exchange(
                {"redirect_uri": base() + "/auth/facebook/callback", "code": code}
            )
            user = exchange(
                {"grant_type": "fb_exchange_token", "fb_exchange_token": user}
            )
            pages = []
            after = None
            for _ in range(20):
                params = {"fields": "id,name,access_token,tasks", "limit": 100}
                if after:
                    params["after"] = after
                r = requests.get(
                    graph() + "/me/accounts",
                    params=params,
                    headers={"Authorization": "Bearer " + user},
                    timeout=20,
                )
                r.raise_for_status()
                result = r.json()
                pages.extend(
                    p
                    for p in result["data"]
                    if "CREATE_CONTENT" in p.get("tasks", [])
                    or "MANAGE" in p.get("tasks", [])
                )
                if not result.get("paging", {}).get("next"):
                    break
                after = result["paging"]["cursors"]["after"]
            if not pages:
                raise ValueError(
                    "No Page with content access was returned. Check your Page permissions."
                )
            k = secrets.token_urlsafe(30)
            session["page_choice"] = k
            remember(k, (user, pages))
    except (requests.RequestException, ValueError, KeyError, Warning, OAuth2Error):
        return redirect("/?connection=failed#channels")
    return redirect("/#channels")


def choices():
    key = session.get("page_choice")
    if not key:
        return []
    try:
        return [{"id": p["id"], "name": p["name"]} for p in pending(key, False)[1]]
    except ValueError:
        session.pop("page_choice", None)
        return []


def choose_page(page_id):
    key = session.get("page_choice")
    user, pages = pending(key, False)
    p = next((p for p in pages if p["id"] == page_id), None)
    if not p:
        raise ValueError("Select a Page returned by Facebook.")
    save(
        FB,
        {
            "page_id": p["id"],
            "name": p["name"],
            "page_token": p["access_token"],
            "user_token": user,
        },
    )
    session.pop("page_choice")
    pending(key)
