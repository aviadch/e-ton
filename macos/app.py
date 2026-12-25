"""Finder entry point and unattended launchd executable for E-Ton."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import certifi

from eton import delivery, onboarding, schedule
from eton.__main__ import load_profile, main
from eton.locale import ISRAEL

HOME = Path.home() / ".e-ton"
SITE = "https://e-ton.netlify.app/"


def ask(title, text, *buttons, field=None):
    alert = Cocoa.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    for button in buttons or ("סגירה",):
        alert.addButtonWithTitle_(button)
    if field is not None:
        alert.setAccessoryView_(field)
        alert.window().setInitialFirstResponder_(field)
    return alert.runModal() - Cocoa.NSAlertFirstButtonReturn


def working(title, action):
    alert = Cocoa.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_("אפשר להמתין כאן עד לסיום הפעולה.")
    spinner = Cocoa.NSProgressIndicator.alloc().initWithFrame_(((0, 0), (260, 14)))
    spinner.setIndeterminate_(True)
    spinner.startAnimation_(None)
    alert.setAccessoryView_(spinner)
    alert.layout()
    window = alert.window()
    window.center()
    window.makeKeyAndOrderFront_(None)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(action)
            while not task.done():
                Cocoa.NSRunLoop.currentRunLoop().runUntilDate_(
                    Cocoa.NSDate.dateWithTimeIntervalSinceNow_(0.08)
                )
            return task.result()
    finally:
        window.orderOut_(None)


def choose_settings():
    """Return the imported choices, or None once the reader closes the window."""
    while True:
        choice = ask(
            "ברוכים הבאים לעיתון",
            "כדי להתחיל, בחרו את הקובץ שהורדתם מאתר עיתון:\nE-Ton.settings.json\n\n"
            "עדיין אין לכם קובץ? בחרו באתר מה לקרוא, הורידו את הקובץ וחזרו לחלון הזה.",
            "בחירת קובץ ההגדרות",
            "יצירת קובץ באתר",
            "סגירה",
        )
        if choice == 1:
            subprocess.run(["/usr/bin/open", SITE], check=True)
            continue
        if choice != 0:
            return None
        panel = Cocoa.NSOpenPanel.openPanel()
        panel.setMessage_("בחרו את קובץ ההגדרות שהורדתם מאתר עיתון")
        panel.setAllowedFileTypes_(["json"])
        panel.setDirectoryURL_(
            Cocoa.NSURL.fileURLWithPath_(str(Path.home() / "Downloads"))
        )
        if panel.runModal() != Cocoa.NSModalResponseOK:
            continue
        try:
            return onboarding.read_setup(panel.URL().path())
        except (ValueError, OSError, RecursionError):
            ask("קובץ ההגדרות לא תקין", "הורידו קובץ חדש מאתר עיתון ונסו שוב.")


def setup():
    choices = choose_settings()
    if choices is None:
        return False
    profile, plan = choices
    if plan and getattr(sys, "frozen", False):
        app = Path(sys.executable).resolve().parents[2]
        if app.parent not in (Path("/Applications"), Path.home() / "Applications"):
            ask(
                "העבירו את עיתון לתיקיית היישומים",
                "כדי להפעיל את התזמון, פתחו את E-Ton מתוך Applications ונסו שוב.",
            )
            return False
    settings = profile["delivery"]
    email = settings["mode"] == "email"
    lines = [
        ", ".join(p["name"] for p in profile["publishers"]),
        f"עד {profile['max_articles']} כתבות במהדורה",
    ]
    if profile["interests"]:
        lines.append("לסוכן אישי • " + ", ".join(profile["interests"]))
    if plan:
        days = " ".join(
            "אבגדהוש"[schedule.DAY_NAMES.index(d)] + "׳" for d in plan["days"]
        )
        lines.append(f"בימים {days} בשעה {plan['time']} לפי שעון המחשב")
    else:
        lines.append("הכנה לפי בקשה בלבד")
    if email:
        lines.extend(
            [
                f"מאת {settings['sender']}",
                f"אל {settings['kindle']}",
                "היישום יבדוק את החיבור וישתמש בסיסמת יישום בצרור המפתחות של ה־Mac.",
            ]
        )
    elif settings["mode"] == "manual":
        lines.append("העלאה ידנית ל־Kindle")
    else:
        lines.append("שמירה במחשב")
    confirm = "אישור שליחה קבועה" if plan and email else "אישור והתקנה"
    if ask("להגדיר את עיתון במחשב הזה?", "\n".join(lines), "ביטול", confirm) != 1:
        return False
    password = None
    if email and not delivery.read_keychain_password(settings):
        field = Cocoa.NSSecureTextField.alloc().initWithFrame_(((0, 0), (290, 26)))
        if (
            ask(
                "סיסמת יישום לדואר",
                f"הזינו סיסמת יישום עבור {settings['sender']}. הבדיקה לא תשלח הודעה.",
                "ביטול",
                "בדיקה ושמירה",
                field=field,
            )
            != 1
        ):
            return False
        password = str(field.stringValue()).strip()
        field.setStringValue_("")
        if settings["smtp_host"] == "smtp.gmail.com":
            password = password.replace(" ", "")
    try:
        working(
            "הגדרת עיתון במחשב…",
            lambda: onboarding.install(HOME, profile, plan, password=password),
        )
    except FileExistsError:
        ask("כבר קיימות הגדרות", "ההגדרות הקיימות נשמרו. פתחו את היישום מחדש.")
        return False
    except (OSError, ValueError, subprocess.SubprocessError):
        ask(
            "ההתקנה לא הושלמה",
            "בדקו את חיבור הרשת, סיסמת היישום והרשאות המחשב ונסו שוב.",
        )
        return False
    return True


def reader(fresh):
    profile = load_profile(HOME / "profile.json")
    mode = profile["delivery"]["mode"]
    args = ["--home", str(HOME)]
    scheduled = schedule.plist_path(HOME).exists()
    actions = ["הכנת מהדורה", "פתיחת התיקייה"]
    if scheduled:
        actions.append("ביטול התזמון")
    choice = ask(
        "ההגדרה הושלמה" if fresh else "עיתון",
        "אפשר להכין את המהדורה של היום מאתרי המקור. זמינות הכתבות משתנה בין האתרים.\n"
        + profile["schedule"],
        "סגירה",
        *actions,
    )
    if choice == 3 and scheduled:
        if (
            ask(
                "לבטל את התזמון?",
                "המהדורות שכבר נשמרו יישארו במחשב.",
                "חזרה",
                "ביטול התזמון",
            )
            == 1
        ):
            schedule.remove(HOME)
        return
    if choice == 2:
        subprocess.run(
            [
                "/usr/bin/open",
                str(HOME / "editions" if (HOME / "editions").exists() else HOME),
            ],
            check=True,
        )
    if choice != 1:
        return
    date = datetime.now(ISRAEL).date().isoformat()
    epub = HOME / "editions" / date / "E-Ton.epub"
    try:
        working(
            "הכנת המהדורה…", lambda: main([*args, "schedule", "run", "--date", date])
        )
        if not epub.is_file():
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError):
        ask("לא נמצאו כתבות חדשות לקריאה", "בדקו את חיבור הרשת או נסו שוב מאוחר יותר.")
        return
    subprocess.run(["/usr/bin/open", "-R", str(epub)], check=True)
    if mode == "local" or epub.with_suffix(".sent").exists():
        return
    if epub.with_suffix(".sending").exists():
        ask("מצב השליחה לא ידוע", "בדקו את תיבת הדואר ואת ה־Kindle לפני ניסיון נוסף.")
        return
    action = (
        "שליחה אל " + profile["delivery"]["kindle"]
        if mode == "email"
        else "פתיחת אתר ההעלאה של Amazon"
    )
    if ask("המהדורה מוכנה", action, "סגירה", "המשך") == 1:
        working(
            "העברה ל־Kindle…", lambda: delivery.send(epub, profile["delivery"], True)
        )
        if mode == "email":
            ask("שרת הדואר קיבל את הקובץ", "יש לבדוק במכשיר שהמהדורה הגיעה ל־Kindle.")


if __name__ == "__main__":
    os.umask(0o077)
    # Standalone Macs may have no Python or OpenSSL certificate store.
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    if len(sys.argv) > 1:
        main()
    else:
        import Cocoa

        app = Cocoa.NSApplication.sharedApplication()
        app.setActivationPolicy_(Cocoa.NSApplicationActivationPolicyRegular)
        app.finishLaunching()
        app.activateIgnoringOtherApps_(True)
        try:
            fresh = not (HOME / "profile.json").exists()
            if not fresh or setup():
                reader(fresh)
        except (OSError, ValueError, subprocess.SubprocessError):
            ask(
                "הפעולה לא הושלמה",
                "בדקו את הגדרות עיתון במחשב. אם ניסיתם לשלוח מהדורה, בדקו את מצב השליחה לפני ניסיון נוסף.",
            )
