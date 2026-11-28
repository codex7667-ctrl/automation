"""Run the single-user video workspace behind a private GitHub Codespaces port."""

import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from flask import Flask, abort, jsonify, request, send_file, session
from werkzeug.serving import WSGIRequestHandler
from filelock import FileLock

from . import (
    desk_accounts as channels,
    desk_jobs as jobs,
    desk_revenue as revenue,
    discovery,
)
from .activity import monitor
from .project import MEMORY, OUTPUT, SECRETS, episode_path, read, save

STATIC = Path(__file__).with_name("static")
PREFS = jobs.DESK / "preferences.json"
scan_lock = threading.Lock()


def settings():
    return (
        read(PREFS)
        if PREFS.exists()
        else {"targets": [], "public": False, "kids": False}
    )


def refresh():
    if not scan_lock.acquire(blocking=False):
        return

    def fetch():
        try:
            discovery.refresh()
        finally:
            scan_lock.release()

    threading.Thread(target=fetch, daemon=True).start()


def boolean(data, key):
    v = data.get(key, False)
    if not isinstance(v, bool):
        raise ValueError("Invalid " + key + " option.")
    return v


def delivery(data, long_form=False):
    dest = jobs.targets(data.get("targets", []))
    state = channels.status()
    for name in dest:
        if not state[name]["connected"]:
            raise ValueError("Connect " + name.title() + " in Channels first.")
        if name == "facebook" and long_form and not state[name]["long_video"]:
            raise ValueError(
                "Connect through Facebook Login for full-length Page videos."
            )
    return {
        "targets": dest,
        "public": boolean(data, "public"),
        "kids": boolean(data, "kids"),
    }


def create_app():
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    SECRETS.mkdir(exist_ok=True)
    jobs.DESK.mkdir(parents=True, exist_ok=True)
    MEMORY.mkdir(parents=True, exist_ok=True)
    key = SECRETS / "desk-session.json"
    with FileLock(str(key) + ".lock"):
        if not key.exists():
            save(key, {"value": secrets.token_hex(32)})
        app.secret_key = read(key)["value"]
    app.config.update(
        TRUSTED_HOSTS=["localhost", "127.0.0.1", urlsplit(channels.base()).hostname],
        MAX_CONTENT_LENGTH=32768,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=channels.base().startswith("https://"),
    )
    app.register_blueprint(channels.accounts)

    @app.before_request
    def guard():
        if request.method == "POST":
            expected = session.get("csrf", "")
            actual = request.headers.get("X-Studio-Token", "")
            if (
                not expected
                or not secrets.compare_digest(expected, actual)
                or not request.is_json
            ):
                abort(403)

    @app.after_request
    def protect(response):
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        if request.path.startswith(("/api/", "/auth/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(ValueError)
    def bad(e):
        return jsonify(error=str(e)[:450]), 400

    @app.errorhandler(requests.RequestException)
    def network(e):
        return jsonify(
            error="The source or account provider could not complete this request. Check the connection and try again."
        ), 502

    @app.get("/")
    def home():
        return send_file(STATIC / "desk.html")

    @app.get("/api/state")
    def state():
        if (
            discovery.CACHE.exists()
            and time.time() - discovery.CACHE.stat().st_mtime > 21600
        ):
            refresh()
        token = session.setdefault("csrf", secrets.token_urlsafe(28))
        catalog = discovery.catalog()
        entries = [
            {k: v for k, v in row.items() if k != "notes"} for row in catalog["items"]
        ]
        report = read(revenue.REPORT) if revenue.REPORT.exists() else {"rows": []}
        return jsonify(
            csrf=token,
            topics=entries,
            updated=catalog["updated"],
            warnings=catalog["warnings"],
            scanning=scan_lock.locked(),
            categories=discovery.CATEGORIES,
            episodes=jobs.episodes(),
            jobs=jobs.recent(),
            models=jobs.model_rows(),
            channels=channels.status(),
            pages=channels.choices(),
            preferences=settings(),
            revenue=report,
        )

    @app.get("/media/<key>/<filename>")
    def media(key, filename):
        if (
            filename not in ("video.mp4", "cover.jpg", "captions.srt")
            or not episode_path(key).exists()
        ):
            abort(404)
        path = OUTPUT / key / filename
        if not path.is_file():
            abort(404)
        return send_file(
            path,
            conditional=True,
            as_attachment=request.args.get("download") == "1",
            download_name=key + path.suffix,
        )

    @app.post("/api/discover")
    def discover():
        refresh()
        return jsonify(ok=True), 202

    @app.post("/api/build")
    def build():
        d = request.json
        row = next(
            (x for x in discovery.catalog()["items"] if x["id"] == d.get("topic")), None
        )
        if not row:
            raise ValueError("Refresh and choose an available topic.")
        fmt = d.get("format")
        opt = delivery(d, fmt == "video")
        ident = jobs.start(
            row,
            fmt,
            d.get("scenes"),
            opt["targets"],
            opt["public"],
            opt["kids"],
            source_notes=boolean(d, "source_notes"),
            voice=d.get("voice"),
            pronunciations=d.get("pronunciations"),
            art_mode=d.get("art_mode", "drawn"),
        )
        return jsonify(id=ident), 202

    @app.post("/api/publish")
    def publish():
        d = request.json
        p = episode_path(d.get("episode", ""))
        meta = OUTPUT / p.stem / "metadata.json"
        if not p.is_file() or not meta.is_file():
            raise ValueError("Select a completed video.")
        m = read(meta)
        ep = read(p)
        full = m["format"] == "1280x720/24fps" and (
            ep["channel"].get("delivery") == "video" or m["duration"] > 90
        )
        opt = delivery(d, full)
        if not opt["targets"]:
            raise ValueError("Choose at least one channel.")
        return jsonify(id=jobs.enqueue(p.stem, "upload", opt)), 202

    @app.post("/api/retry")
    def retry():
        jobs.retry(request.json.get("job", ""))
        return jsonify(ok=True)

    @app.post("/api/preferences")
    def preferences():
        save(PREFS, delivery(request.json))
        return jsonify(ok=True)

    @app.post("/api/connect/<platform>")
    def connect(platform):
        return jsonify(url=channels.start(platform, boolean(request.json, "revenue")))

    @app.post("/api/page")
    def page():
        channels.choose_page(request.json.get("page", ""))
        return jsonify(ok=True)

    @app.post("/api/revenue")
    def earnings():
        return jsonify(revenue.update())

    return app


class Quiet(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    app = create_app()
    threading.Thread(target=jobs.worker, daemon=True).start()
    threading.Thread(target=monitor, daemon=True).start()
    if (
        not discovery.CACHE.exists()
        or time.time() - discovery.CACHE.stat().st_mtime > 21600
    ):
        refresh()
    port = int(os.getenv("STUDIO_DESK_PORT", "8787"))
    print("Studio dashboard: " + channels.base(), flush=True)
    app.run(
        host="127.0.0.1",
        port=port,
        threaded=True,
        use_reloader=False,
        debug=False,
        request_handler=Quiet,
    )


if __name__ == "__main__":
    main()
