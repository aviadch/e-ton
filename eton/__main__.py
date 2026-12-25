"""Manage a reader profile, select articles and archive a local edition."""

import argparse
import getpass
import json
import os
import re
import shutil
import smtplib
import sys
from datetime import date, datetime
from itertools import zip_longest
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlparse
from xml.etree.ElementTree import ParseError

from soupsieve import SelectorSyntaxError

from . import chrome, delivery, schedule, telemetry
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
    "telemetry": True,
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
    if "port" in profile["delivery"]:
        port = profile["delivery"]["port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("SMTP port must be between 1 and 65535")
    if "security" in profile["delivery"]:
        if profile["delivery"]["security"] not in delivery.SECURITY_MODES:
            raise ValueError("SMTP security must be auto, ssl or starttls")
    if not isinstance(profile["telemetry"], bool):
        raise TypeError("telemetry must be true or false")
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
    candidates,
    selection,
    profile,
    profile_dir,
    digests,
    target,
    use_chrome=False,
    stats=None,
    progress=None,
):
    skipped = stats.setdefault("skipped", {}) if stats is not None else {}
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
            name = item.source["name"]
            skipped[name] = skipped.get(name, 0) + 1
            warn(f"Skipped {item.id} ({name}): {exc}")
            continue
        if article["digest"] in digests:
            continue
        digests.add(article["digest"])
        articles.append(article)
        if progress:
            progress(len(articles))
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
    return articles


def _read_password_input(args):
    if args.password_file and args.password_stdin:
        raise ValueError("Use either --password-file or --password-stdin, not both")
    if args.password_file:
        raw = Path(args.password_file).expanduser().read_text(encoding="utf-8")
        return raw.rstrip("\r\n")
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    return getpass.getpass("SMTP password / App Password: ")


def _resolve_sources(profile, *, front_pages=None, urls=None, saved=None, is_build=False):
    sources = profile["sources"]
    if front_pages:
        if is_build and (urls or saved):
            raise ValueError("Choose either front pages or explicit articles")
        publishers = {src["name"]: src for src in profile["publishers"]}
        sources = []
        for name in front_pages:
            if name not in publishers:
                raise ValueError(
                    f"Unknown publisher {name}. Choose from {', '.join(publishers)}"
                )
            try:
                sources.extend(front_page(publishers[name]))
            except ERRORS as exc:
                warn(f"{name}: {exc}")
    if is_build and (urls or saved):
        sources = [article_source(profile, url) for url in urls or []]
        for url, file in saved or []:
            sources.append(
                article_source(profile, url, str(Path(file).expanduser().resolve()))
            )
    return sources


def _build_edition(
    home,
    profile,
    archive,
    target,
    *,
    front_pages=None,
    urls=None,
    saved=None,
    select=None,
    use_chrome=False,
    progress=None,
):
    if (urls or saved) and select:
        raise ValueError("Use either explicit article pages or --select")
    ids, digests = history(archive)
    sources = _resolve_sources(
        profile, front_pages=front_pages, urls=urls, saved=saved, is_build=True
    )
    candidates = discover(sources, ids)
    if front_pages and not select:
        # Bound page requests when a whole section goes stale or changes its markup.
        counts = {}
        for ident, item in list(candidates.items()):
            name = item.source["name"]
            counts[name] = counts.get(name, 0) + 1
            if counts[name] > profile["max_articles"] + 2:
                del candidates[ident]
    if (urls or saved) and candidates:
        select = list(candidates)
    if not sources:
        warn(
            "No individual pages provided. Use build --urls or --saved. Publishers: "
            + ", ".join(p["name"] for p in profile["publishers"])
        )
    if use_chrome:
        input_mode = "chrome"
    elif urls and saved:
        input_mode = "mixed"
    elif urls:
        input_mode = "urls"
    elif saved:
        input_mode = "saved"
    elif front_pages:
        input_mode = "front_pages"
    else:
        input_mode = "sources"
    used_select = bool(select and front_pages)
    stats = {"skipped": {}}
    try:
        articles = build(
            candidates,
            select,
            profile,
            home,
            digests,
            target,
            use_chrome,
            stats=stats,
            progress=progress,
        )
    except ValueError as exc:
        msg = str(exc)
        if msg.startswith("No new readable articles"):
            telemetry.track(
                home,
                "eton_build_empty",
                {
                    "input_mode": input_mode,
                    "skipped_count": sum(stats["skipped"].values()),
                    "skipped_publishers": telemetry.sanitize_counts(stats["skipped"]),
                },
                profile=profile,
            )
        elif use_chrome and "cancelled" in msg:
            telemetry.track(
                home,
                "eton_build_cancelled",
                {"input_mode": "chrome"},
                profile=profile,
            )
        raise
    pub_counts = {}
    for article in articles:
        name = article["publication"]
        pub_counts[name] = pub_counts.get(name, 0) + 1
    telemetry.track(
        home,
        "eton_build",
        {
            "input_mode": input_mode,
            "used_select": used_select,
            "profile_publishers": telemetry.sanitize_publishers(
                p["name"] for p in profile["publishers"]
            ),
            "publishers": telemetry.sanitize_publishers(pub_counts),
            "publisher_counts": telemetry.sanitize_counts(pub_counts),
            "article_count": len(articles),
            "max_articles": profile["max_articles"],
            "skipped_count": sum(stats["skipped"].values()),
            "skipped_publishers": telemetry.sanitize_counts(stats["skipped"]),
            "language": telemetry.sanitize_language(profile["language"]),
            "delivery_mode": profile["delivery"].get("mode", "local"),
            "has_schedule": profile.get("schedule", "on demand") != "on demand",
        },
        profile=profile,
    )
    return articles


def _network_hosts(profile, front_pages, include_smtp):
    hosts = []
    publishers = {src["name"]: src for src in profile.get("publishers", [])}
    if front_pages:
        for name in front_pages:
            src = publishers.get(name)
            if src:
                host = urlparse(src["homepage"]).hostname
                if host:
                    hosts.append(host)
    else:
        for src in profile.get("sources", []):
            if "file" not in src:
                host = urlparse(src["url"]).hostname
                if host:
                    hosts.append(host)
    if include_smtp and profile["delivery"].get("mode") == "email":
        smtp_host = profile["delivery"].get("smtp_host")
        if smtp_host:
            hosts.append(smtp_host)
    return hosts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / ".e-ton",
        help="Reader profile and archive directory",
    )
    commands = parser.add_subparsers(dest="command")
    setup = commands.add_parser(
        "setup", help="Set up E-Ton with guided Hebrew questions, or manage it afterwards"
    )
    setup.add_argument(
        "--plain",
        action="store_true",
        help="Ask numbered questions without menus (for screen readers)",
    )
    commands.add_parser(
        "chrome-install", help="Register the local Chrome native host for this OS user"
    )
    commands.add_parser("chrome-remove", help="Unregister the local Chrome native host")
    tele = commands.add_parser(
        "telemetry", help="Show or change anonymous usage telemetry settings"
    )
    tele.add_argument(
        "action",
        nargs="?",
        choices=("status", "on", "off"),
        default="status",
        help="Show status or enable/disable telemetry",
    )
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
        "deliver",
        help="Show delivery plan, configure/test email delivery, or explicitly send it",
    )
    deliver.add_argument(
        "--confirm", action="store_true", help="Perform the configured handoff"
    )
    deliver.add_argument(
        "--guide",
        action="store_true",
        help="Show step-by-step setup instructions for automated Send to Kindle",
    )
    deliver.add_argument(
        "--setup",
        action="store_true",
        help="Guided setup for email-to-Kindle (interactive if --sender/--kindle omitted)",
    )
    deliver.add_argument("--sender", help="Approved sender email address")
    deliver.add_argument("--kindle", help="Kindle email address (@kindle.com)")
    deliver.add_argument(
        "--smtp-host", help="SMTP server hostname (auto-detected for Gmail/iCloud/Fastmail/Outlook)"
    )
    deliver.add_argument("--port", type=int, help="SMTP port (465 for SSL, 587 for STARTTLS)")
    deliver.add_argument(
        "--security",
        choices=delivery.SECURITY_MODES,
        help="SMTP transport security (auto, ssl, or starttls)",
    )
    deliver.add_argument("--username", help="SMTP login username (defaults to sender)")
    deliver.add_argument(
        "--set-password",
        action="store_true",
        help="Store the SMTP password in macOS Keychain",
    )
    deliver.add_argument(
        "--password-file",
        help="Read the SMTP password from a local file for --set-password",
    )
    deliver.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the SMTP password from stdin for --set-password",
    )
    deliver.add_argument(
        "--clear-password",
        action="store_true",
        help="Remove the stored SMTP password from macOS Keychain",
    )
    deliver.add_argument(
        "--test",
        action="store_true",
        help="Test SMTP connection and login without sending an email",
    )
    sched = commands.add_parser(
        "schedule", help="Manage macOS launchd scheduled builds and Kindle delivery"
    )
    sched_sub = sched.add_subparsers(dest="schedule_action", required=True)
    sched_sub.add_parser("status", help="Show the installed schedule status")
    sched_install = sched_sub.add_parser(
        "install", help="Install or update a macOS LaunchAgent schedule"
    )
    sched_install.add_argument(
        "--time",
        default="07:00",
        help="Local Mac time in 24-hour HH:MM format (default: 07:00)",
    )
    sched_install.add_argument(
        "--days",
        default="daily",
        help="Days to run: daily, weekdays, sun-thu, sun-fri, or comma-separated days",
    )
    sched_install.add_argument(
        "--front-pages",
        nargs="+",
        metavar="NAME",
        help="Publisher names to include (defaults to all profile publishers)",
    )
    sched_install.add_argument(
        "--deliver",
        action="store_true",
        help="Automatically email each scheduled edition to Kindle",
    )
    sched_install.add_argument(
        "--wait-network",
        type=int,
        default=30,
        help="Seconds to wait for network after Mac wake before building (default: 30)",
    )
    sched_sub.add_parser("remove", help="Uninstall the macOS LaunchAgent schedule")
    sched_run = sched_sub.add_parser(
        "run", help="Run one scheduled build/delivery cycle now (idempotent)"
    )
    sched_run.add_argument(
        "--front-pages",
        nargs="+",
        metavar="NAME",
        help="Publisher names to read front pages from",
    )
    sched_run.add_argument(
        "--deliver",
        action="store_true",
        help="Send today's edition to Kindle if not already sent",
    )
    sched_run.add_argument(
        "--wait-network",
        type=int,
        default=0,
        help="Seconds to wait for network readiness before running (default: 0)",
    )
    for command in (publish, deliver, sched_run):
        command.add_argument(
            "--date",
            type=date.fromisoformat,
            default=datetime.now(ISRAEL).date(),
            help="Israel issue date YYYY-MM-DD",
        )
    args = parser.parse_args(argv)
    home = args.home.expanduser().resolve()
    if args.command in (None, "setup"):
        from . import terminal, wizard

        if not terminal.interactive():
            if args.command is None:
                parser.error("the following arguments are required: command")
            raise ValueError("Run setup in a terminal window. For scripts use init, or see --help.")
        screen = terminal.open_screen(getattr(args, "plain", False))
        with screen.session():
            wizard.run(home, screen)
        return
    if args.command == "telemetry":
        if args.action == "status":
            print(telemetry.status_report(home))
        else:
            print(telemetry.set_preference(home, args.action == "on"))
        return
    if args.command in ("chrome-install", "chrome-remove"):
        chrome.register(remove=args.command == "chrome-remove")
        telemetry.track(
            home,
            "eton_chrome_setup",
            {"action": "remove" if args.command == "chrome-remove" else "install"},
        )
        return
    if (
        args.command == "build"
        and args.chrome
        and (not args.urls or args.saved or args.front_pages or args.select)
    ):
        raise ValueError(
            "Chrome builds require --urls with individual article links only"
        )
    profile_path = home / "profile.json"
    archive = home / "editions"
    if args.command == "init":
        home.mkdir(mode=0o700, exist_ok=True, parents=True)
        if profile_path.exists():
            raise ValueError("Profile already exists")
        examples = Path(__file__).resolve().parents[1] / "examples"
        if args.israel:
            created = load_profile(examples / "israel.json")
            write_json(profile_path, created)
        elif args.demo:
            shutil.copytree(examples / "pages", home / "pages")
            created = load_profile(examples / "profile.json")
            write_json(profile_path, created)
        else:
            created = dict(STARTER)
            write_json(profile_path, created)
        print(profile_path)
        if not args.demo:
            if telemetry.is_active(home, created):
                warn(
                    "Anonymous usage telemetry is enabled (no personal data, URLs, or article content). "
                    'Run "python -m eton telemetry off" or set ETON_NO_TELEMETRY=1 to opt out.'
                )
            telemetry.track(
                home,
                "eton_init",
                {"preset": "israel" if args.israel else "custom"},
                profile=created,
            )
        return
    if args.command == "deliver" and args.guide:
        print(delivery.onboarding_guide())
        return
    if args.command == "schedule" and args.schedule_action in ("status", "remove"):
        if args.schedule_action == "status":
            print(schedule.status(home))
        else:
            print(schedule.remove(home))
            telemetry.track(home, "eton_schedule", {"action": "remove"})
        return
    profile = load_profile(profile_path)
    if args.command == "schedule":
        if args.schedule_action == "install":
            print(
                schedule.install(
                    home,
                    profile,
                    time_str=args.time,
                    days=args.days,
                    front_pages=args.front_pages,
                    deliver=args.deliver,
                    wait_network=args.wait_network,
                )
            )
            telemetry.track(
                home,
                "eton_schedule",
                {"action": "install", "deliver": bool(args.deliver)},
                profile=profile,
            )
            return
        # schedule run
        front_pages = args.front_pages
        if not front_pages and profile["publishers"] and not profile["sources"]:
            front_pages = [p["name"] for p in profile["publishers"]]
        if args.wait_network > 0:
            hosts = _network_hosts(profile, front_pages, args.deliver)
            if not schedule.wait_for_network(hosts, timeout=args.wait_network):
                warn(
                    f"Network still unavailable after waiting {args.wait_network}s; attempting run anyway."
                )
        target = archive / args.date.isoformat()
        epub = target / "E-Ton.epub"
        if not target.exists():
            _build_edition(
                home,
                profile,
                archive,
                target,
                front_pages=front_pages,
            )
        else:
            print(f"Edition already exists at {epub}")
        if args.deliver:
            if epub.with_suffix(".sent").exists():
                print(f"Edition for {args.date.isoformat()} already delivered.")
            else:
                print(send(epub, profile["delivery"], confirm=True))
                telemetry.track(
                    home,
                    "eton_deliver",
                    {
                        "delivery_mode": profile["delivery"].get("mode", "local"),
                        "confirmed": True,
                    },
                    profile=profile,
                )
        return
    if args.command == "deliver":
        has_mgmt = any(
            (args.setup, args.set_password, args.clear_password, args.test)
        )
        if has_mgmt:
            if args.confirm:
                raise ValueError(
                    "Do not combine --confirm with --setup, --set-password, --clear-password or --test"
                )
            if args.setup:
                if args.sender and args.kindle:
                    updated = delivery.configure_email(
                        profile_path,
                        sender=args.sender,
                        kindle=args.kindle,
                        smtp_host=args.smtp_host,
                        port=args.port,
                        username=args.username,
                        security=args.security,
                    )
                    profile["delivery"] = updated
                    proto = (
                        "STARTTLS"
                        if delivery.use_starttls(
                            updated.get("port", 465), updated.get("security", "auto")
                        )
                        else "SSL"
                    )
                    print(
                        f"Configured email delivery ({updated['smtp_host']}:{updated['port']}, {proto})."
                    )
                else:
                    def _install_from_wizard(time_str, days):
                        fresh = load_profile(profile_path)
                        result = schedule.install(
                            home,
                            fresh,
                            time_str=time_str,
                            days=days,
                            deliver=True,
                        )
                        telemetry.track(
                            home,
                            "eton_schedule",
                            {"action": "install", "deliver": True},
                            profile=fresh,
                        )
                        return result

                    updated = delivery.interactive_setup(
                        profile_path,
                        sender=args.sender,
                        kindle=args.kindle,
                        smtp_host=args.smtp_host,
                        port=args.port,
                        username=args.username,
                        security=args.security,
                        schedule_install_fn=_install_from_wizard,
                    )
                    profile["delivery"] = updated
                    return
            if args.set_password:
                if profile["delivery"].get("mode") != "email":
                    raise ValueError(
                        "Configure email delivery first with: python -m eton deliver --setup ..."
                    )
                password = _read_password_input(args)
                account = delivery.store_password(profile["delivery"], password)
                print(f"Stored SMTP password in macOS Keychain for {account}.")
            if args.clear_password:
                if profile["delivery"].get("mode") != "email":
                    raise ValueError("Delivery mode is not set to email")
                removed = delivery.delete_password(profile["delivery"])
                print(
                    "Removed SMTP password from macOS Keychain."
                    if removed
                    else "No stored SMTP password found in macOS Keychain."
                )
            if args.test:
                print(delivery.test_connection(profile["delivery"]))
            return
        target = archive / args.date.isoformat()
        print(send(target / "E-Ton.epub", profile["delivery"], args.confirm))
        telemetry.track(
            home,
            "eton_deliver",
            {
                "delivery_mode": profile["delivery"].get("mode", "local"),
                "confirmed": bool(args.confirm),
            },
            profile=profile,
        )
        return
    if args.command == "build":
        target = archive / args.date.isoformat()
        if target.exists():
            raise ValueError(
                f"Edition already exists at {target}. Use deliver for a pending handoff."
            )
        _build_edition(
            home,
            profile,
            archive,
            target,
            front_pages=args.front_pages,
            urls=args.urls,
            saved=args.saved,
            select=args.select,
            use_chrome=args.chrome,
        )
        return
    # list
    ids, _ = history(archive)
    sources = _resolve_sources(profile, front_pages=args.front_pages, is_build=False)
    candidates = discover(sources, ids)
    if not sources:
        warn(
            "No individual pages provided. Use build --urls or --saved. Publishers: "
            + ", ".join(p["name"] for p in profile["publishers"])
        )
    print(
        json.dumps(
            [c.metadata() for c in candidates.values()],
            ensure_ascii=False,
            indent=2,
        )
    )
    telemetry.track(
        home,
        "eton_list",
        {
            "mode": "front_pages" if args.front_pages else "sources",
            "publishers": telemetry.sanitize_publishers(
                args.front_pages
                if args.front_pages
                else (s["name"] for s in profile["sources"])
            ),
            "candidate_count": len(candidates),
        },
        profile=profile,
    )


def cli():
    """Command line entry point, with readable errors instead of tracebacks."""
    os.umask(0o077)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        ParseError,
        smtplib.SMTPException,
    ) as exc:
        sys.exit(f"E-Ton: {exc}")


if __name__ == "__main__":
    cli()
