"""Observe the single Codespace worker without interrupting a model or render."""

import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

from filelock import FileLock

from .desk_jobs import DESK, recent
from .project import episode_path, read, save

SNAPSHOT = DESK / "build-activity.json"
INTERVAL = 5


def lock_owners():
    """Map each Linux advisory lock's device and inode to its current owner."""
    try:
        lines = Path("/proc/locks").read_text().splitlines()
    except OSError:
        return None
    owners = {}
    for line in lines:
        fields = line.split()
        if len(fields) >= 8 and fields[1:4] == ["FLOCK", "ADVISORY", "WRITE"]:
            major, minor, inode = fields[5].split(":")
            owners[os.makedev(int(major, 16), int(minor, 16)), int(inode)] = int(
                fields[4]
            )
    return owners


def owner(path, owners):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return owners.get((st.st_dev, st.st_ino))


def local_model_sockets(pid):
    """Only examine the worker's own established connections to local Ollama."""
    url = urlsplit(os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
    if url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return set()
    port = url.port or (443 if url.scheme == "https" else 80)
    local_addresses = {
        "0100007F",
        "00000000000000000000000001000000",
        "0000000000000000FFFF00000100007F",
    }
    sockets = set()
    for table in ("tcp", "tcp6"):
        try:
            rows = Path(f"/proc/{pid}/net/{table}").read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            address, hexport = fields[2].split(":")
            if (
                fields[3] == "01"
                and address in local_addresses
                and int(hexport, 16) == port
            ):
                sockets.add(f"socket:[{fields[9]}]")
    owned = set()
    for fd in Path(f"/proc/{pid}/fd").glob("*"):
        try:
            target = os.readlink(fd)
        except OSError:
            continue
        if target in sockets:
            owned.add(target)
    return owned


def model_cpu_ticks():
    """Sample Ollama runner CPU counters without exposing its command line."""
    result = {}
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if (proc / "comm").read_text().strip() != "ollama":
                continue
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if args[1:2] != [b"runner"]:
                continue
            stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            result[proc.name, stat[19]] = int(stat[11]) + int(stat[12])
        except (OSError, IndexError, ValueError):
            continue
    return result


def cpu_sample(before, after, seconds):
    shared = before.keys() & after.keys()
    if not shared or seconds <= 0:
        return None
    ticks = sum(max(0, after[key] - before[key]) for key in shared)
    return {
        "used": round(ticks / os.sysconf("SC_CLK_TCK"), 1),
        "window": round(seconds),
    }


def checkpoint(path):
    try:
        with path.open() as f:
            ep = json.load(f)
            return {
                "at": os.fstat(f.fileno()).st_mtime,
                "scenes": len(ep.get("scenes", [])),
                "total": len(ep["channel"].get("beats", [])),
                "planned": bool(ep.get("plan")),
            }
    except FileNotFoundError:
        return None


def observe(job, old, owners, previous_sockets, now):
    path = episode_path(job["episode"])
    status, stage = job["status"], job["stage"]
    state = status
    connections = set()
    point = old.get("checkpoint")
    if status == "running":
        point = checkpoint(path)
        pid = owner(DESK / "worker.lock", owners) if owners is not None else None
        if owners is None:
            state = "unconfirmed"
        elif not pid:
            state = "stopped"
        elif owner(Path(str(path) + ".lock"), owners) != pid:
            state = "unassigned"
        else:
            state = "working"
            if stage == "Writing":
                connections = local_model_sockets(pid)
                if connections & previous_sockets:
                    state = "model"
    events = list(old.get("events", []))
    if status == "queued":
        if owners is None:
            state = "unconfirmed"
        elif not owner(DESK / "worker.lock", owners):
            state = "stopped"
    if (status, stage) != (old.get("status"), old.get("stage")):
        events.append([job["updated"], stage])
    if (
        point
        and point != old.get("checkpoint")
        and status == "running"
        and stage == "Writing"
    ):
        text = (
            f"Saved {point['scenes']} of {point['total']} scenes"
            if point["scenes"]
            else "Outline saved"
            if point["planned"]
            else "Episode created"
        )
        events.append([point["at"], text])
    if state != old.get("state") and state in {"model", "stopped", "unassigned"}:
        events.append(
            [
                now,
                {
                    "model": "Worker connected to the local writer",
                    "stopped": "No studio worker detected",
                    "unassigned": "Worker released this episode",
                }[state],
            ]
        )
    events.sort(key=lambda item: item[0])
    return {
        "status": status,
        "stage": stage,
        "state": state,
        "checkpoint": point,
        "events": events[-8:],
    }, connections


def monitor(keep_running=lambda: True):
    DESK.mkdir(parents=True, exist_ok=True)
    with FileLock(str(DESK / "activity.lock")):
        try:
            previous = read(SNAPSHOT)["jobs"]
        except (OSError, ValueError, KeyError):
            previous = {}
        sockets = {}
        ticks, last_sample = {}, time.monotonic()
        while keep_running():
            try:
                now = time.time()
                owners = lock_owners()
                records, current_sockets = {}, {}
                for job in recent():
                    key = job["id"]
                    if job["status"] in {"queued", "running"} or key in previous:
                        records[key], current_sockets[key] = observe(
                            job,
                            previous.get(key, {}),
                            owners,
                            sockets.get(key, set()),
                            now,
                        )
                timed = time.monotonic()
                local = [r for r in records.values() if r["state"] == "model"]
                fresh = model_cpu_ticks() if local else {}
                for record in local:
                    record["local_cpu"] = cpu_sample(ticks, fresh, timed - last_sample)
                ticks, last_sample = fresh, timed
                active = any(
                    r["status"] in {"running", "queued"} for r in records.values()
                )
                if active or records != previous or not SNAPSHOT.exists():
                    save(SNAPSHOT, {"checked": now, "jobs": records})
                previous, sockets = records, current_sockets
            except (OSError, ValueError, KeyError, sqlite3.Error):
                logging.exception("Could not sample build activity")
            time.sleep(INTERVAL)
