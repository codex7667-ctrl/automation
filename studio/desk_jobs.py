"""Persistent, single-worker production queue for the private Codespace."""

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager

import requests
from filelock import FileLock, Timeout

from . import discovery
from .project import ROOT, MEMORY, OUTPUT, read, save, new_episode, episode_path
from .writers import Router, providers, write_episode
from .story_format import story_channel
from .render import render
from .publish import publish

DESK = MEMORY.parent / "desk"
WAKE = threading.Event()


@contextmanager
def database():
    DESK.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DESK / "jobs.sqlite", timeout=12)) as conn:
        conn.row_factory = sqlite3.Row
        with conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, episode TEXT, kind TEXT, params TEXT, status TEXT, stage TEXT, error TEXT, created REAL, updated REAL)"
            )
            yield conn


def recent():
    with database() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT id,episode,kind,status,stage,error,created,updated FROM jobs ORDER BY created DESC LIMIT 100"
            )
        ]


def enqueue(episode, kind, params):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT id FROM jobs WHERE episode=? AND status IN ('queued','running')",
            (episode,),
        ).fetchone()
        if old:
            raise ValueError("This episode already has a job in the queue.")
        ident = uuid.uuid4().hex
        now = time.time()
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?)",
            (
                ident,
                episode,
                kind,
                json.dumps(params),
                "queued",
                "Queued",
                "",
                now,
                now,
            ),
        )
    WAKE.set()
    return ident


def targets(values):
    if not isinstance(values, list) or any(
        v not in ("youtube", "facebook") for v in values
    ):
        raise ValueError("Choose a supported channel.")
    return list(dict.fromkeys(values))


def voice_settings(mapping, voice):
    if (
        not isinstance(mapping, dict)
        or len(mapping) > 30
        or not all(
            isinstance(k, str)
            and isinstance(v, str)
            and 0 < len(k.strip()) <= 70
            and 0 < len(v.strip()) <= 90
            for k, v in mapping.items()
        )
    ):
        raise ValueError("Enter a name and its spoken spelling on each line.")
    if voice not in (None, "M1", "F1"):
        raise ValueError("Choose one of the two studio voices.")
    return {k.strip(): v.strip() for k, v in mapping.items()}


def start(
    item,
    fmt,
    count,
    platforms,
    public,
    kids,
    source_notes=False,
    voice=None,
    pronunciations=None,
    art_mode="drawn",
):
    if fmt not in ("short", "video") or count not in (
        [4] if fmt == "short" else [12, 24, 40, 60]
    ):
        raise ValueError("Choose a supported format and length.")
    channel = story_channel(read(ROOT / "channel.json"), count)
    if art_mode not in ("drawn", "ai"):
        raise ValueError("Choose an available illustration style.")
    channel["art_mode"] = art_mode
    spoken = voice_settings({} if pronunciations is None else pronunciations, voice)
    if voice:
        channel["voice"] = voice
    if spoken:
        channel["pronunciations"] = {**channel.get("pronunciations", {}), **spoken}
    channel.update(
        delivery=fmt,
        series=item["category"],
        audience="Viewers interested in "
        + item["category"]
        + " and accessible, factual documentary storytelling in English.",
    )
    source = {k: item[k] for k in ("title", "url", "notes")}
    source["notes"] = discovery.source_notes(item)
    if len(source["notes"]) < max(100, count * 20):
        raise ValueError(
            "This source has too little detail for that length. Choose another topic or a shorter format."
        )
    with FileLock(str(DESK / "create.lock"), timeout=8):
        ep = new_episode(source, channel)
        ep["id"] += f"-{fmt}-{count}"
        if art_mode == "ai":
            ep["id"] += "-ai"
        if source_notes:
            ep["id"] += "-notes"
        if voice or spoken:
            settings = json.dumps(
                [channel["voice"], channel.get("pronunciations", {})], sort_keys=True
            )
            ep["id"] += "-" + hashlib.sha256(settings.encode()).hexdigest()[:10]
        p = episode_path(ep["id"])
        if not p.exists():
            save(p, ep)
        elif (
            read(p).get("rendered")
            and (OUTPUT / p.stem / "video.mp4").is_file()
            and (OUTPUT / p.stem / "metadata.json").is_file()
        ):
            raise ValueError("This episode is already in your library.")
        return enqueue(
            ep["id"],
            "build",
            {
                "targets": targets(platforms),
                "public": public,
                "kids": kids,
                "source_notes": source_notes,
            },
        )


def retry(key):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT episode,status FROM jobs WHERE id=?", (key,)
        ).fetchone()
        if not row or row["status"] != "failed":
            raise ValueError("Select a stopped job.")
        if db.execute(
            "SELECT 1 FROM jobs WHERE episode=? AND status IN ('queued','running')",
            (row["episode"],),
        ).fetchone():
            raise ValueError("Another job for this episode is active.")
        db.execute(
            "UPDATE jobs SET status='queued',stage='Queued',error='',updated=? WHERE id=?",
            (time.time(), key),
        )
    WAKE.set()


def mark(key, status, stage, error=""):
    with database() as db:
        db.execute(
            "UPDATE jobs SET status=?,stage=?,error=?,updated=? WHERE id=?",
            (status, stage, error, time.time(), key),
        )


def active_models():
    try:
        u = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        r = requests.get(u + "/api/tags", timeout=2)
        r.raise_for_status()
        installed = [m["name"] for m in r.json()["models"]]
    except (requests.RequestException, KeyError, ValueError):
        installed = []
    route = providers()
    if not any(n.startswith("ollama") for n in route):
        route += [
            "ollama:" + m
            for m in installed
            if not any(x in m.lower() for x in ("embed", "bge-", "nomic-"))
        ]
    return route, installed


def model_rows():
    route, installed = active_models()
    cd = OUTPUT / "provider-cooldowns.json"
    cool = read(cd) if cd.exists() else {}
    rows = []
    for name in route:
        model = name.partition(":")[2] or (
            os.getenv("OLLAMA_MODEL", "")
            if name == "ollama"
            else os.getenv(
                name.upper() + "_MODEL",
                {"gemini": "gemini-3.1-flash-lite", "groq": "openai/gpt-oss-20b"}.get(
                    name, ""
                ),
            )
        )
        local = name.startswith("ollama")
        state = (
            ("Ready" if model in installed else "Unavailable")
            if local
            else "Key configured"
        )
        if cool.get(name, 0) > time.time():
            state = "Cooling down"
        rows.append(
            {
                "name": model,
                "provider": "Ollama" if local else name.title(),
                "state": state,
                "role": "Writer",
                "resume": cool.get(name, 0),
            }
        )
    from . import narrator
    from .story import MODEL

    rows.extend(
        [
            {
                "name": "Supertonic 3",
                "provider": "Local",
                "state": "Installed"
                if all(
                    (narrator.ROOT / file).is_file()
                    for file in [*narrator.FILES, "helper.py"]
                )
                else "Setup required",
                "role": "Narration",
            },
            {
                "name": "DreamShaper",
                "provider": "Local",
                "state": "Installed" if MODEL.is_file() else "Setup required",
                "role": "Illustration",
            },
        ]
    )
    return rows


def run(job):
    key = job["id"]
    opts = json.loads(job["params"])
    p = episode_path(job["episode"])
    with FileLock(str(p) + ".lock", timeout=2):
        ep = read(p)
        finished = (
            ep.get("rendered")
            and (OUTPUT / p.stem / "video.mp4").is_file()
            and (OUTPUT / p.stem / "metadata.json").is_file()
        )
        if job["kind"] == "build" and not finished:
            mark(key, "running", "Writing")
            route, _ = active_models()
            write_episode(
                ep,
                p,
                Router(names=route, cooldown_path=OUTPUT / "provider-cooldowns.json"),
                **({"use_outline": True} if opts.get("source_notes") else {}),
            )
            mark(key, "running", "Rendering")
            render(
                ep,
                progress=lambda detail: mark(key, "running", "Rendering · " + detail),
            )
            ep["rendered"] = True
            save(p, ep)
        for target in opts["targets"]:
            mark(key, "running", "Uploading to " + target.title())
            publish(ep, p, target, opts["public"], opts["kids"])
    mark(key, "done", "Complete")


def worker():
    DESK.mkdir(parents=True, exist_ok=True)
    try:
        guard = FileLock(str(DESK / "worker.lock"))
        guard.acquire(timeout=0)
    except Timeout:
        return
    try:
        with database() as db:
            db.execute(
                "UPDATE jobs SET status='queued',stage='Resuming' WHERE status='running'"
            )
        while True:
            with database() as db:
                row = db.execute(
                    "SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1"
                ).fetchone()
            if row is None:
                WAKE.wait(3)
                WAKE.clear()
                continue
            try:
                run(row)
            except Exception as exc:
                if isinstance(exc, requests.RequestException):
                    message = (
                        "The provider returned "
                        + str(
                            exc.response.status_code
                            if exc.response is not None
                            else "a connection error"
                        )
                        + ". Check the connection and retry."
                    )
                elif isinstance(exc, ValueError):
                    message = str(exc)[:400]
                elif isinstance(exc, Timeout):
                    message = (
                        "This episode is in use. Retry when the other job finishes."
                    )
                else:
                    message = (
                        type(exc).__name__
                        + " during production. Check the model installation and retry from the saved checkpoint."
                    )
                mark(row["id"], "failed", "Needs attention", message)
    finally:
        guard.release()


def episodes():
    result = []
    for p in sorted(
        MEMORY.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        ep = read(p)
        key = ep["id"]
        dest = OUTPUT / key
        finished = (dest / "video.mp4").is_file() and (dest / "metadata.json").is_file()
        m = read(dest / "metadata.json") if finished else {}
        chan = ep["channel"]
        scenes = ep.get("scenes", [])
        total = len(chan.get("beats", []))
        lock = FileLock(str(p) + ".lock")
        try:
            lock.acquire(timeout=0)
            lock.release()
            busy = False
        except Timeout:
            busy = True
        shots = len({f.name.split("-")[1] for f in dest.glob("tmp*/shot-*.mp4")})
        state = (
            "Ready"
            if finished
            else ("Rendering" if len(scenes) == total else "Writing")
            if busy
            else "Saved draft"
        )
        result.append(
            {
                "id": key,
                "title": m.get("title")
                or ep.get("plan", {}).get("title")
                or ep["source"]["title"],
                "state": state,
                "scenes": len(scenes),
                "total": total,
                "rendered_scenes": shots,
                "format": "Short"
                if chan.get("delivery") == "short"
                or "720x1280" in m.get("format", "")
                or chan.get("format") is None
                and not finished
                else "Video",
                "duration": m.get("duration"),
                "cover": (dest / "cover.jpg").is_file(),
                "category": chan.get("series", "Library"),
                "uploads": {
                    k: v.get("stage", "") for k, v in ep.get("uploads", {}).items()
                },
                "writer": (ep.get("writers") or [""])[-1],
            }
        )
    return result
