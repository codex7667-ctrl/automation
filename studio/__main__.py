import argparse
import sys
from pathlib import Path

import requests
from filelock import FileLock, Timeout

from .project import (
    MEMORY,
    OUTPUT,
    ROOT,
    discover,
    episode_path,
    new_episode,
    read,
    save,
)
from .render import checked_video, render
from .writers import Router, write_episode


def parser():
    cli = argparse.ArgumentParser(
        prog="python -m studio", description="Personal video studio"
    )
    commands = cli.add_subparsers(dest="command", required=True)
    story_demo = commands.add_parser(
        "story-demo", help="Render the illustrated Apollo story with neural narration"
    )
    story_demo.add_argument(
        "--history",
        action="store_true",
        help="Render the four-shot Roman aqueduct example with historical plates",
    )
    commands.add_parser("demo", help="Render the included narrated episode offline")
    commands.add_parser("discover", help="Show the next unused feed story")
    create = commands.add_parser(
        "create", help="Discover, write and render one episode"
    )
    create.add_argument(
        "--format", choices=["illustrated", "vertical"], default="illustrated"
    )
    create.add_argument(
        "--scenes",
        type=int,
        default=6,
        help="Shot count for a new illustrated story, 4 to 96",
    )
    create.add_argument(
        "--history",
        action="store_true",
        help="Discover history stories from the US National Archives and Library of Congress",
    )
    create.add_argument(
        "--narrate-outline",
        action="store_true",
        help="Use the fact-checked outline as narration, saving per-scene writing calls",
    )
    create.add_argument(
        "--short",
        action="store_true",
        help="Make a four-scene portrait illustrated Short",
    )
    create.add_argument(
        "--art",
        choices=["drawn", "ai"],
        default="drawn",
        help="Use CPU-drawn panels or AI-painted pictures",
    )
    inputs = create.add_mutually_exclusive_group()
    inputs.add_argument(
        "--source", type=str, help="JSON with title, url and factual notes"
    )
    inputs.add_argument(
        "--resume", metavar="ID", help="Continue from the last saved scene"
    )
    create.add_argument(
        "--upload-to",
        nargs="+",
        choices=["youtube", "facebook"],
        default=[],
        help="Submit the finished video to these connected accounts",
    )
    create.add_argument(
        "--public", action="store_true", help="Submit publicly when using --upload-to"
    )
    create.add_argument(
        "--made-for-kids",
        action="store_true",
        help="Mark a YouTube submission as made for kids",
    )
    commands.add_parser("list", help="List saved episodes and progress")
    for cmd in ("render", "publish", "insights"):
        p = commands.add_parser(cmd)
        p.add_argument("id")
        if cmd == "insights":
            p.add_argument("platform", choices=["youtube", "facebook"])
        if cmd == "publish":
            p.add_argument("platform", choices=["youtube", "facebook"])
            p.add_argument(
                "--public",
                action="store_true",
                help="Publish publicly (YouTube private and Facebook draft by default)",
            )
            p.add_argument(
                "--made-for-kids",
                action="store_true",
                help="Mark the YouTube upload as made for kids",
            )
    commands.add_parser(
        "youtube-login", help="Authorize the YouTube channel on this computer"
    )
    return cli


def main():
    args = parser().parse_args()
    if (
        args.command == "create"
        and (args.public or args.made_for_kids)
        and not args.upload_to
    ):
        raise ValueError(
            "Choose a platform with --upload-to when setting upload options."
        )
    channel = read(ROOT / "channel.json")
    MEMORY.mkdir(parents=True, exist_ok=True)
    if args.command == "discover":
        source = discover(channel)
        print(source["title"], source["url"], source["notes"][:420], sep="\n")
        return
    if args.command == "youtube-login":
        from .publish import youtube_login

        youtube_login()
        return
    if args.command == "list":
        for path in sorted(MEMORY.glob("*.json")):
            ep = read(path)
            print(
                f"{ep['id']}  {len(ep['scenes'])}/{len(ep['channel']['beats'])} scenes  {ep['source']['title']}"
            )
        return
    if args.command == "story-demo":
        demo_id = "pont-du-gard-story" if args.history else "apollo-camera-story"
        path = episode_path(demo_id)
    elif args.command == "demo":
        path = episode_path("moon")
    elif args.command == "create" and not args.resume:
        from .story_format import STORY, story_channel

        if args.history:
            channel = {
                **channel,
                "series": "history",
                "audience": "People who enjoy illustrated history documentaries in English.",
                "feeds": [
                    "https://prologue.blogs.archives.gov/feed/",
                    "https://blogs.loc.gov/loc/feed/",
                ],
            }
        if args.short and args.format != "illustrated":
            raise ValueError("Choose the illustrated format for --short.")
        if args.format == "illustrated":
            if args.short:
                args.scenes = 4
            channel = story_channel(channel, args.scenes)
            channel["art_mode"] = args.art
            if args.short:
                channel["delivery"] = "short"
        with FileLock(str(MEMORY / "discovery.lock"), timeout=5):
            pending = []
            if not args.source:
                for candidate in sorted(
                    MEMORY.glob("*.json"), key=lambda p: p.stat().st_mtime
                ):
                    prior = read(candidate)
                    if prior.get("channel", {}).get("series") != channel.get("series"):
                        continue
                    if prior.get("channel", {}).get("format") != channel.get("format"):
                        continue
                    if prior["id"] in (
                        "moon",
                        "apollo-camera-story",
                        "pont-du-gard-story",
                    ):
                        continue
                    if args.format == "illustrated" and (
                        prior["channel"].get("delivery", "video")
                        != channel.get("delivery", "video")
                        or prior["channel"].get("art_mode", "drawn") != args.art
                        or len(prior["channel"].get("beats", [])) != args.scenes
                    ):
                        continue
                    remaining = set(prior.get("pending_uploads", [])) & set(
                        args.upload_to
                    )
                    if not prior.get("rendered") or remaining:
                        pending.append(candidate)
            if pending:
                path = pending[0]
            else:
                source = read(Path(args.source)) if args.source else discover(channel)
                episode = new_episode(source, channel)
                if channel.get("format") == STORY:
                    episode["id"] += f"-story-{args.scenes}"
                    if args.short:
                        episode["id"] += "-short"
                    if args.art == "ai":
                        episode["id"] += "-ai"
                if args.history:
                    episode["id"] += "-history"
                path = episode_path(episode["id"])
                if not path.exists():
                    save(path, episode)
    else:
        path = episode_path(args.resume if args.command == "create" else args.id)
    with FileLock(str(path) + ".lock", timeout=1):
        if args.command == "story-demo" and not path.exists():
            from .story_format import story_channel

            example = read(ROOT / "examples" / (demo_id + ".json"))
            save(
                path,
                {**example, "channel": story_channel(channel, len(example["scenes"]))},
            )
        if args.command == "demo" and not path.exists():
            save(path, {**read(ROOT / "examples" / "moon.json"), "channel": channel})
        episode = read(path)
        if args.command == "create":
            print("Episode:", episode["id"], flush=True)
            if args.upload_to:
                episode["pending_uploads"] = sorted(
                    set(episode.get("pending_uploads", [])) | set(args.upload_to)
                )
                save(path, episode)
            write_episode(
                episode,
                path,
                Router(cooldown_path=OUTPUT / "provider-cooldowns.json"),
                use_outline=args.narrate_outline,
            )
        if args.command in ("story-demo", "demo", "create", "render"):
            video = None
            if args.command == "create" and episode.get("rendered"):
                try:
                    video, _ = checked_video(episode)
                except (OSError, ValueError):
                    pass
            if video is None:
                video = render(episode)
                episode["rendered"] = True
                save(path, episode)
            print(video, flush=True)
            if args.command == "create" and args.upload_to:
                from .publish import publish

                for platform in dict.fromkeys(args.upload_to):
                    publish(episode, path, platform, args.public, args.made_for_kids)
                    episode["pending_uploads"].remove(platform)
                    save(path, episode)
        elif args.command == "publish":
            from .publish import publish

            publish(episode, path, args.platform, args.public, args.made_for_kids)
        elif args.command == "insights":
            from .publish import insights

            insights(episode, path, args.platform)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, Timeout, requests.RequestException) as error:
        if isinstance(error, requests.RequestException):
            status = (
                error.response.status_code if error.response is not None else "network"
            )
            print(
                f"Request failed ({status}). Check connectivity, credentials and permissions.",
                file=sys.stderr,
            )
        else:
            print(error, file=sys.stderr)
        sys.exit(1)
