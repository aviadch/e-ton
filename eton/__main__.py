"""Manage a reader profile, select articles and archive a local edition."""

import argparse
import json
import os
import re
import shutil
import sys
from datetime import date, datetime
from itertools import zip_longest
from pathlib import Path
from tempfile import mkdtemp
from xml.etree.ElementTree import ParseError

from soupsieve import SelectorSyntaxError

from . import chrome
from .book import make_book
from .delivery import send
from .locale import ISRAEL
from .sources import (
    ERRORS,
    article_source,
    check_freshness,
    chrome_article,
    discover,
    extract,
    front_page,
    hosts_for,
)

STARTER = {
    "language": "he",
    "max_age_hours": 36,
    "interests": ["חדשות ישראל"],
    "schedule": "on demand",
    "max_articles": 10,
    "sources": [],
    "publishers": [],
    "delivery": {"mode": "local"},
}


def warn(message):
    print(message, file=sys.stderr)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2, ensure_ascii=False)
        file.write("\n")


def load_profile(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON profile object")
    profile = {**STARTER, **data}
    if (
        not isinstance(profile["max_articles"], int)
        or not 1 <= profile["max_articles"] <= 100
    ):
        raise ValueError("max_articles must be between 1 and 100")
    if (
        not isinstance(profile["max_age_hours"], int)
        or not 0 <= profile["max_age_hours"] <= 87600
    ):
        raise ValueError("max_age_hours must be between 0 and 87600")
    if profile["delivery"].get("mode") not in ("local", "manual", "email"):
        raise ValueError("Use local, manual or email delivery")
    if not profile["sources"] and not profile["publishers"]:
        raise ValueError("Add publishers or individual articles to your profile first")
    for src in profile["publishers"]:
        if not src.get("homepage"):
            raise ValueError("Each publisher needs a homepage")
    for src in profile["sources"]:
        if not src.get("url"):
            raise ValueError(
                "Expected an individual article URL in sources. See examples/israel.json for the new profile format."
            )
    for src in [*profile["publishers"], *profile["sources"]]:
        if not src["name"].strip() or not src["section"].strip():
            raise ValueError("Each source needs a publication name and section")
        hosts_for(src)
        src.setdefault("language", profile["language"])
    for obj in [profile, *profile["publishers"], *profile["sources"]]:
        if not re.fullmatch("[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", obj["language"]):
            raise ValueError("Invalid language code")
    return profile


def history(archive):
    ids, digests = set(), set()
    for manifest in archive.glob("????-??-??/articles.json"):
        for row in json.loads(manifest.read_text(encoding="utf-8")):
            ids.add(row["id"])
            digests.add(row["digest"])
    return ids, digests


def build(
    candidates, selection, profile, profile_dir, digests, target, use_chrome=False
):
    if selection:
        missing = set(selection) - candidates.keys()
        if missing:
            raise ValueError("Selection has changed. Run list again before building.")
        items = [candidates[i] for i in dict.fromkeys(selection)]
    else:
        by_publisher = {}
        for item in candidates.values():
            by_publisher.setdefault(item.source["name"], []).append(item)
        items = (
            item
            for batch in zip_longest(*by_publisher.values())
            for item in batch
            if item is not None
        )
    if use_chrome:
        items = list(items)[: profile["max_articles"]]
        captured = chrome.collect(items)
    articles = []
    for item in items:
        try:
            article = (
                chrome_article(item, captured[item.id])
                if use_chrome
                else extract(item, profile_dir)
            )
            if "homepage" in item.source and "file" not in item.source:
                check_freshness(article, profile["max_age_hours"])
        except (*ERRORS, SelectorSyntaxError, RecursionError) as exc:
            warn(f"Skipped {item.id} ({item.source['name']}): {exc}")
            continue
        if article["digest"] in digests:
            continue
        digests.add(article["digest"])
        articles.append(article)
        if len(articles) == profile["max_articles"]:
            break
    if not articles:
        raise ValueError("No new readable articles. No edition created.")
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(mkdtemp(dir=target.parent))
    try:
        make_book(stage / "E-Ton.epub", articles, profile["language"], target.name)
        write_json(
            stage / "articles.json",
            [{k: v for k, v in a.items() if k != "blocks"} for a in articles],
        )
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print(f"{target / 'E-Ton.epub'} ({len(articles)} articles)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / ".e-ton",
        help="Reader profile and archive directory",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "chrome-install", help="Register the local Chrome native host for this OS user"
    )
    commands.add_parser("chrome-remove", help="Unregister the local Chrome native host")
    init = commands.add_parser(
        "init", help="Create a new profile without overwriting existing preferences"
    )
    presets = init.add_mutually_exclusive_group()
    presets.add_argument(
        "--israel",
        action="store_true",
        help="Use the six Israeli national and business publishers",
    )
    presets.add_argument(
        "--demo", action="store_true", help="Copy offline sample sources"
    )
    listing = commands.add_parser(
        "list",
        help="List configured articles or discover links from selected publishers",
    )
    publish = commands.add_parser("build", help="Create an EPUB without sending it")
    publish.add_argument(
        "--chrome",
        action="store_true",
        help="Ask Chrome to import explicitly selected article URLs",
    )
    for command in (listing, publish):
        command.add_argument(
            "--front-pages",
            nargs="+",
            metavar="NAME",
            help="Read article links from named publisher homepages",
        )
    publish.add_argument(
        "--urls",
        nargs="+",
        metavar="URL",
        help="Individual article pages in priority order",
    )
    publish.add_argument(
        "--saved",
        nargs=2,
        action="append",
        metavar=("URL", "HTML"),
        help="Original URL and local copy of an article. Repeat for several pages.",
    )
    publish.add_argument(
        "--select", nargs="+", metavar="ID", help="Ordered article IDs from list"
    )
    deliver = commands.add_parser(
        "deliver", help="Show delivery plan, or explicitly send/open it"
    )
    deliver.add_argument(
        "--confirm", action="store_true", help="Perform the configured handoff"
    )
    for command in (publish, deliver):
        command.add_argument(
            "--date",
            type=date.fromisoformat,
            default=datetime.now(ISRAEL).date(),
            help="Israel issue date YYYY-MM-DD",
        )
    args = parser.parse_args(argv)
    if args.command in ("chrome-install", "chrome-remove"):
        chrome.register(remove=args.command == "chrome-remove")
        return
    if (
        args.command == "build"
        and args.chrome
        and (not args.urls or args.saved or args.front_pages or args.select)
    ):
        raise ValueError(
            "Chrome builds require --urls with individual article links only"
        )
    home = args.home.expanduser().resolve()
    profile_path = home / "profile.json"
    archive = home / "editions"
    if args.command == "init":
        home.mkdir(mode=0o700, exist_ok=True, parents=True)
        if profile_path.exists():
            raise ValueError("Profile already exists")
        examples = Path(__file__).resolve().parents[1] / "examples"
        if args.israel:
            write_json(profile_path, load_profile(examples / "israel.json"))
        elif args.demo:
            shutil.copytree(examples / "pages", home / "pages")
            write_json(profile_path, load_profile(examples / "profile.json"))
        else:
            write_json(profile_path, STARTER)
        print(profile_path)
        return
    profile = load_profile(profile_path)
    if args.command in ("build", "deliver"):
        target = archive / args.date.isoformat()
        if args.command == "deliver":
            print(send(target / "E-Ton.epub", profile["delivery"], args.confirm))
            return
        if target.exists():
            raise ValueError(
                f"Edition already exists at {target}. Use deliver for a pending handoff."
            )
    ids, digests = history(archive)
    sources = profile["sources"]
    if args.front_pages:
        if args.command == "build" and (args.urls or args.saved):
            raise ValueError("Choose either front pages or explicit articles")

        publishers = {src["name"]: src for src in profile["publishers"]}
        sources = []
        for name in args.front_pages:
            if name not in publishers:
                raise ValueError(
                    f"Unknown publisher {name}. Choose from {', '.join(publishers)}"
                )
            try:
                sources.extend(front_page(publishers[name]))
            except ERRORS as exc:
                warn(f"{name}: {exc}")
    if args.command == "build" and (args.urls or args.saved):
        if args.select:
            raise ValueError("Use either explicit article pages or --select")
        sources = [article_source(profile, url) for url in args.urls or []]
        for url, file in args.saved or []:
            sources.append(
                article_source(profile, url, str(Path(file).expanduser().resolve()))
            )
    candidates = discover(sources, ids)
    if args.command == "build" and args.front_pages and not args.select:
        # Bound page requests when a whole section goes stale or changes its markup.
        counts = {}
        for ident, item in list(candidates.items()):
            name = item.source["name"]
            counts[name] = counts.get(name, 0) + 1
            if counts[name] > profile["max_articles"] + 2:
                del candidates[ident]
    if args.command == "build" and (args.urls or args.saved) and candidates:
        args.select = list(candidates)
    if not sources:
        warn(
            "No individual pages provided. Use build --urls or --saved. Publishers: "
            + ", ".join(p["name"] for p in profile["publishers"])
        )
    if args.command == "list":
        print(
            json.dumps(
                [c.metadata() for c in candidates.values()],
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        build(candidates, args.select, profile, home, digests, target, args.chrome)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        ParseError,
    ) as exc:
        sys.exit(f"E-Ton: {exc}")
