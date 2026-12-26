"""Terminal onboarding and the everyday menu, in Hebrew.

Answers take the same shape as the website's settings file and pass the same checks.
Nothing is written until the reader approves the summary.
"""

import copy
import json
import os
import re
import shlex
import shutil
import smtplib
import subprocess
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from . import delivery, onboarding, schedule
from .__main__ import _build_edition, load_profile
from .locale import ISRAEL
from .terminal import Back, Option

SECTIONS = ("תוכן", "תזמון", "קבלה", "אישור")
DAY_LABELS = ("ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת")
MODES = {
    "local": "שמירה במחשב",
    "manual": "העלאה ידנית לקינדל",
    "email": "שליחה לקינדל בדואר אלקטרוני",
}
PASSWORD_HINTS = {
    "Gmail": "מפעילים אימות דו־שלבי ויוצרים סיסמת יישום חדשה",
    "iCloud Mail": "בתפריט הכניסה והאבטחה בוחרים בסיסמאות ייעודיות ליישומים",
    "Fastmail": "יוצרים סיסמת יישום עם הרשאה לשליחת דואר",
    "Outlook": "חלק מהחשבונות חוסמים סיסמת יישום ואז כדאי לבחור ספק אחר",
}
NETWORK = (OSError, smtplib.SMTPException)
FAILURES = (OSError, ValueError, KeyError, subprocess.SubprocessError, smtplib.SMTPException)


def defaults():
    preset = json.loads((onboarding.EXAMPLES / "israel.json").read_text(encoding="utf-8"))
    return {
        "version": 1,
        "publishers": [p["name"] for p in preset["publishers"]],
        "interests": preset["interests"],
        "max_articles": preset["max_articles"],
        "schedule": None,
        "delivery": {"mode": "local"},
    }


# Validators


def _english(value):
    if re.search("[א-ת]", value):
        raise ValueError("המקלדת בעברית ויש לעבור לאנגלית")
    return value


def _count(value):
    if not (value.isdecimal() and 1 <= int(value) <= 100):
        raise ValueError("יש להזין מספר בין 1 ל־100")
    return int(value)


def _time(value):
    try:
        return "{:02d}:{:02d}".format(*schedule.parse_time(value))
    except ValueError:
        raise ValueError("יש להזין שעה ודקות, למשל 07:00") from None


def _address(value):
    try:
        return onboarding._email(_english(value))
    except ValueError as exc:
        if "E-Ton" in str(exc):
            raise ValueError("כתובת הדואר לא תקינה") from None
        raise


def _sender(value):
    value = _address(value)
    if not delivery.preset_for(value):
        raise ValueError("הספק לא נתמך כאן ויש לבחור כתובת מהרשימה")
    return value


def _kindle(value):
    value = _address(value)
    if not value.lower().endswith("@kindle.com"):
        raise ValueError("זו לא כתובת של קינדל")
    return value


def _settings_file(value):
    try:
        # A file dragged into the window arrives quoted or with escaped spaces.
        path = Path(shlex.split(value)[0]).expanduser()
        onboarding.read_setup(path)
    except (OSError, ValueError, IndexError, TypeError, RecursionError):
        raise ValueError("הקובץ לא נמצא או לא תקין") from None
    return json.loads(path.read_text(encoding="utf-8"))


# Questions. Each one changes `data` and may raise Back.


def ask_publishers(ui, data):
    names = defaults()["publishers"]
    data["publishers"] = ui.check(
        "מקורות חדשות",
        [Option(name, name) for name in names],
        data["publishers"],
        required="יש לבחור לפחות מקור אחד",
    )


def ask_count(ui, data):
    def nudge(text, amount):
        number = int(text) if text.isdecimal() else data["max_articles"]
        return str(min(100, max(1, number + amount)))

    data["max_articles"] = ui.ask(
        "כמה כתבות לכל היותר בכל מהדורה",
        _count,
        default=str(data["max_articles"]),
        step=nudge,
    )


def ask_interests(ui, data):
    data["interests"] = ui.check(
        "תחומי עניין לסוכן אישי",
        [Option(topic, topic) for topic in onboarding.OPTIONS["topics"]],
        data["interests"],
        hint=(
            "משמשים רק כשסוכן חכם בוחר את הכתבות",
            "במהדורה רגילה הכתבות נבחרות לפי הסדר באתרים",
        ),
    )


CADENCES = {
    "daily": schedule.DAY_NAMES,
    "sun-thu": schedule.DAY_NAMES[:5],
    "sun-fri": schedule.DAY_NAMES[:6],
}


def ask_cadence(ui, data):
    plan = data["schedule"]
    current = None
    if plan:
        same = (k for k, days in CADENCES.items() if list(days) == plan["days"])
        current = "custom" if data.get("_pick_days") else next(same, "custom")
    choice = ui.select(
        "מתי להכין את העיתון",
        [
            Option(None, "רק כשאבקש"),
            Option("daily", "בכל יום"),
            Option("sun-thu", "בימים ראשון עד חמישי"),
            Option("sun-fri", "בימים ראשון עד שישי"),
            Option("custom", "בימים שאבחר"),
        ],
        default=current,
    )
    data["_pick_days"] = choice == "custom"
    if choice is None:
        data["schedule"] = None
        return
    data["schedule"] = {"days": list(CADENCES["sun-thu"]), "time": "07:00", **(plan or {})}
    if choice != "custom":
        data["schedule"]["days"] = list(CADENCES[choice])


def ask_days(ui, data):
    data["schedule"]["days"] = ui.check(
        "ימי ההכנה",
        [Option(d, label) for d, label in zip(schedule.DAY_NAMES, DAY_LABELS, strict=True)],
        data["schedule"]["days"],
        required="יש לבחור לפחות יום אחד",
    )


def ask_time(ui, data):
    data["schedule"]["time"] = ui.ask(
        "שעת ההכנה",
        _time,
        default=data["schedule"]["time"],
        hint=("לפי שעון המחשב", "אם המחשב ישן, המהדורה תוכן כשיתעורר"),
    )


def ask_mode(ui, data):
    options = [
        Option("local", MODES["local"], "קובץ לקריאה בכל יישום ספרים, גם בלי רשת"),
        Option("manual", MODES["manual"], "מעלים את הקובץ לאתר של אמזון כשנוח"),
    ]
    if sys.platform == "darwin":
        options.append(Option("email", MODES["email"], "דורש הגדרה חד־פעמית של כחמש דקות"))
    current = data["delivery"]
    mode = ui.select("איך לקבל את העיתון", options, default=current["mode"])
    data["delivery"] = {**current, "mode": mode} if mode == "email" else {"mode": mode}


def ask_sender(ui, data):
    data["delivery"]["sender"] = ui.ask(
        "כתובת הדואר שממנה יישלח העיתון",
        _sender,
        default=data["delivery"].get("sender", ""),
        hint=("ספקים נתמכים", "Gmail · iCloud · Fastmail · Outlook"),
    )


def ask_kindle(ui, data):
    data["delivery"]["kindle"] = ui.ask(
        "כתובת הדואר של הקינדל",
        _kindle,
        default=data["delivery"].get("kindle", ""),
        hint=("מופיעה באותו עמוד באתר אמזון", "name@kindle.com"),
        link=lambda: webbrowser.open(delivery.AMAZON_SETTINGS_URL),
    )


def approve_sender(ui, data):
    default = "open"
    while True:
        choice = ui.select(
            "אישור השולח באתר אמזון",
            [Option("open", "פתיחת ההגדרות בדפדפן"), Option("done", "הכתובת מאושרת")],
            default=default,
            hint=(
                "אמזון מתעלמת בלי הודעה מכתובות שלא אושרו",
                delivery.AMAZON_SETTINGS_URL,
                "Preferences › Personal Document Settings",
                "מוסיפים לרשימת הכתובות המאושרות את",
                ("title", data["delivery"]["sender"]),
            ),
        )
        if choice == "done":
            return
        webbrowser.open(delivery.AMAZON_SETTINGS_URL)
        default = "done"


def questions(data):
    """Pairs of (section, question) in order. Later ones depend on earlier answers."""
    steps = [(0, ask_publishers), (0, ask_count), (0, ask_interests)]
    if onboarding.can_schedule():
        steps.append((1, ask_cadence))
        if data["schedule"] and data.get("_pick_days"):
            steps.append((1, ask_days))
        if data["schedule"]:
            steps.append((1, ask_time))
    steps.append((2, ask_mode))
    if data["delivery"]["mode"] == "email":
        steps += [(2, ask_sender), (2, approve_sender), (2, ask_kindle)]
    return steps


# Summary


def schedule_text(plan):
    if not plan:
        return "הכנה רק לפי בקשה"
    days = [DAY_LABELS[schedule.DAY_NAMES.index(d)] for d in plan["days"]]
    names = "בכל יום" if len(days) == 7 else "בימים " + ", ".join(days)
    return f"הכנה {names} בשעה {plan['time']}"


def summary(data):
    """Rows of (style, text), one direction per row. Must fit a 24-row window."""
    settings = data["delivery"]
    rows = [
        ("", " · ".join(data["publishers"])),
        ("", f"עד {data['max_articles']} כתבות במהדורה"),
        ("", schedule_text(data["schedule"])),
        ("", MODES[settings["mode"]]),
    ]
    if settings["mode"] == "email":
        rows += [("", settings["sender"]), ("", settings["kindle"])]
    return rows


def review(ui, data):
    recurring = data["schedule"] and data["delivery"]["mode"] == "email"
    options = [Option("save", "אישור שליחה קבועה" if recurring else "אישור והגדרה")]
    options.append(Option(0, "שינוי התוכן"))
    if onboarding.can_schedule():
        options.append(Option(1, "שינוי התזמון"))
    options.append(Option(2, "שינוי דרך הקבלה"))
    return ui.select("להגדיר כך את העיתון", options, hint=summary(data))


def collect(ui, data, *, summary_first=False):
    """Ask everything and return once the reader approves the summary."""
    position = len(questions(data)) if summary_first else 0
    before = None  # Answers to restore if the reader backs out of a change.
    while True:
        steps = questions(data)
        if position == len(steps):
            ui.progress = (3, SECTIONS)
            before = None
            try:
                choice = review(ui, data)
            except Back:
                position -= 1
                continue
            if choice == "save":
                return
            before = copy.deepcopy(data)
            position = next(i for i, step in enumerate(steps) if step[0] == choice)
        section, question = steps[position]
        ui.progress = (section, SECTIONS)
        try:
            question(ui, data)
            position += 1
            steps = questions(data)
            if before and (position == len(steps) or steps[position][0] != section):
                position = len(steps)
        except Back:
            if position == 0 and not before:
                raise
            position -= 1
            if before and (position < 0 or steps[position][0] != section):
                data.clear()
                data.update(before)
                position = len(questions(data))


# Setup


def ask_password(ui, settings):
    """Return a password the mail server accepted, or None when Keychain already has one."""
    if delivery.read_keychain_password(settings):
        return None
    preset = delivery.preset_for(settings["sender"])
    problem = ()
    while True:
        password = ui.ask(
            "סיסמת יישום לדואר",
            lambda value: value or _missing(),
            secret=True,
            hint=(
                *problem,
                ("title", settings["sender"]),
                PASSWORD_HINTS[preset["provider"]],
                preset["app_password_url"],
                "הסיסמה הרגילה של החשבון לא תעבוד כאן",
                "נשמרת רק בצרור המפתחות של המחשב",
            ),
            link=lambda: webbrowser.open(preset["app_password_url"]),
        )
        if preset["provider"] == "Gmail":
            password = password.replace(" ", "")
        try:
            ui.working(
                "בודקים את החיבור לדואר",
                lambda _, secret=password: delivery.test_connection(settings, password=secret),
            )
            return password
        except ValueError:
            problem = (("error", "שרת הדואר דחה את הסיסמה"),)
        except NETWORK:
            problem = (("error", "אין חיבור לשרת הדואר"),)


def _missing():
    raise ValueError("יש להזין סיסמת יישום")


def install(ui, home, data):
    """Save the approved answers. Raises Back when the reader wants to change them."""
    profile, plan = onboarding.parse_setup(
        copy.deepcopy({k: v for k, v in data.items() if not k.startswith("_")})
    )
    password = None
    if profile["delivery"]["mode"] == "email":
        password = ask_password(ui, profile["delivery"])
    ui.working(
        "מגדירים את עיתון",
        lambda _: onboarding.install(home, profile, plan, password=password),
    )


def onboard(ui, home):
    """Return False when the reader moved to the app's own window instead."""
    onboarding.ensure_new(home)
    choices = [
        Option("ask", "הגדרה כאן, צעד אחר צעד", "כמה שאלות קצרות, בערך שתי דקות"),
        Option("file", "קובץ הגדרות מהאתר", "למי שכבר בחרו באתר והורידו קובץ"),
    ]
    if getattr(sys, "frozen", False):
        choices.append(Option("window", "הגדרה בחלון של היישום"))
    answers = defaults()
    while True:
        ui.progress = None
        way = ui.select(
            "ברוכים הבאים",
            choices,
            hint=("עיתון אישי בעברית, מוכן לקריאה בקינדל", "דבר לא נשמר לפני אישור בסוף"),
            back=False,
        )
        if way == "window":
            app = Path(sys.executable).resolve().parents[2]
            subprocess.run(["/usr/bin/open", str(app)], check=True)
            return False
        try:
            data = answers
            if way == "file":
                data = ui.ask(
                    "קובץ ההגדרות מהאתר",
                    _settings_file,
                    hint=(
                        "אפשר לגרור את הקובץ לחלון הזה",
                        "E-Ton.settings.json",
                        "אין קובץ? יוצרים אותו כאן",
                        onboarding.SETTINGS_PAGE,
                    ),
                    link=lambda: webbrowser.open(onboarding.SETTINGS_PAGE),
                )
                if not onboarding.can_schedule():
                    data["schedule"] = None
            approve_and_install(ui, home, data, summary_first=way == "file")
        except Back:
            continue
        ui.progress = None
        ui.say(("", ""), ("done", "עיתון מוכן לשימוש", "✓"), *summary(data), ("", ""))
        return True


def approve_and_install(ui, home, data, *, summary_first):
    while True:
        collect(ui, data, summary_first=summary_first)
        summary_first = True
        try:
            return install(ui, home, data)
        except Back:
            continue
        except FileExistsError:
            raise
        except FAILURES:
            ui.say(("error", "ההגדרה לא הושלמה ולא נשמרו שינויים", "✕"))


# The eton command


def command_path():
    return Path.home() / ".local/bin/eton"


def startup_file():
    return {
        "zsh": Path.home() / ".zshrc",
        "bash": Path.home() / ".bash_profile",
    }.get(Path(os.environ.get("SHELL", "")).name)


def offer_command(ui):
    """Let the Mac app be started by typing eton. Changes files only with consent."""
    path = command_path()
    if not getattr(sys, "frozen", False) or path.exists() or shutil.which("eton"):
        return
    on_path = str(path.parent) in os.environ.get("PATH", "").split(os.pathsep)
    startup = None if on_path else startup_file()
    if not on_path and startup is None:
        return
    hint = ["כדי לפתוח את עיתון בכל חלון מסוף במילה אחת", "ייווצר הקובץ", "~/.local/bin/eton"]
    if startup:
        hint += ["ותתווסף שורה אחת לקובץ", f"~/{startup.name}"]
    try:
        if not ui.select(
            "להוסיף את הפקודה למסוף",
            [Option(True, "הוספת הפקודה"), Option(False, "בלי הפקודה")],
            hint=hint,
        ):
            return
    except Back:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # With no arguments the app opens its window, so ask for the terminal menu.
    path.write_text(
        "#!/bin/sh\n"
        "[ $# -gt 0 ] || set -- setup\n"
        f'exec {shlex.quote(sys.executable)} "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)
    if startup:
        with startup.open("a", encoding="utf-8") as stream:
            stream.write('\n# E-Ton\nexport PATH="$HOME/.local/bin:$PATH"\n')
    ui.say(("done", "הפקודה תפעל בכל חלון מסוף חדש", "✓"), ("", "eton"), ("", ""))


# Everyday menu


def today():
    return datetime.now(ISRAEL).date().isoformat()


def reveal(path):
    if sys.platform == "darwin":
        flag = ["-R"] if path.is_file() else []
        subprocess.run(["/usr/bin/open", *flag, str(path)], check=True)


def make_edition(ui, home, epub):
    profile = load_profile(home / "profile.json")
    names = [p["name"] for p in profile["publishers"]]

    def action(update):
        _build_edition(
            home,
            profile,
            home / "editions",
            epub.parent,
            front_pages=None if profile["sources"] else names,
            progress=lambda n: update(f"{n} מתוך {profile['max_articles']}"),
        )

    try:
        ui.working("אוספים כתבות", action)
    except FAILURES:
        ui.say(
            ("error", "לא נמצאו כתבות חדשות לקריאה", "✕"),
            ("hint", "כדאי לבדוק את החיבור לרשת או לנסות מאוחר יותר"),
            ("", ""),
        )
        return
    count = len(json.loads((epub.parent / "articles.json").read_text(encoding="utf-8")))
    ui.say(
        ("done", f"המהדורה מוכנה, מספר הכתבות {count}", "✓"),
        ("hint", str(epub).replace(str(Path.home()), "~", 1)),
        ("", ""),
    )


def hand_off(ui, epub, settings):
    try:
        ui.working("מעבירים לקינדל", lambda _: delivery.send(epub, settings, True))
    except FAILURES:
        ui.say(("error", "ההעברה לא הושלמה", "✕"))
        if epub.with_suffix(".sending").exists():
            ui.say(("hint", "כדאי לבדוק את הקינדל ואת תיבת הדואר לפני ניסיון נוסף"))
        ui.say(("", ""))
        return
    if settings["mode"] == "email":
        ui.say(
            ("done", "שרת הדואר קיבל את המהדורה", "✓"),
            ("hint", "ההגעה לקינדל עשויה להימשך כמה דקות"),
            ("", ""),
        )


def menu(ui, home):
    """Offer what makes sense right now until the reader leaves."""
    ui.progress = None
    while True:
        profile = load_profile(home / "profile.json")
        settings = profile["delivery"]
        epub = home / "editions" / today() / "E-Ton.epub"
        options = []
        if not epub.is_file():
            options.append(Option("build", "הכנת המהדורה של היום"))
        else:
            if settings["mode"] == "email" and not (
                epub.with_suffix(".sent").exists() or epub.with_suffix(".sending").exists()
            ):
                options.append(Option("send", "שליחת המהדורה לקינדל", settings["kindle"]))
            if settings["mode"] == "manual":
                options.append(Option("send", "פתיחת אתר ההעלאה של אמזון"))
            options.append(Option("reveal", "הצגת המהדורה של היום"))
        if (home / "editions").is_dir():
            options.append(Option("archive", "כל המהדורות"))
        if sys.platform == "darwin" and schedule.plist_path(home).exists():
            options.append(Option("unschedule", "ביטול התזמון"))
        options.append(Option("exit", "סיום"))
        choice = ui.select("מה עכשיו", options, back=False)
        if choice == "exit":
            return
        if choice == "build":
            make_edition(ui, home, epub)
        elif choice == "send":
            if settings["mode"] == "manual":
                reveal(epub)
            hand_off(ui, epub, settings)
        elif choice == "reveal":
            reveal(epub)
        elif choice == "archive":
            reveal(home / "editions")
        elif choice == "unschedule":
            schedule.remove(home)
            ui.say(("done", "התזמון בוטל והמהדורות נשמרו", "✓"), ("", ""))


def run(home, ui):
    fresh = not (home / "profile.json").exists()
    try:
        if fresh:
            if not onboard(ui, home):
                return
            offer_command(ui)
        menu(ui, home)
    except KeyboardInterrupt:
        if fresh and not (home / "profile.json").exists():
            ui.say(("", "ההגדרה בוטלה ולא נשמרו שינויים"))
        raise
