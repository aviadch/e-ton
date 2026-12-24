import json
import os
import smtplib
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from eton.__main__ import main
from eton.delivery import send
from eton.locale import local_date
from eton.sources import Candidate, check_freshness, extract, fetch

SOURCE = {
    "name": "חדשות",
    "section": "בארץ",
    "language": "he",
    "url": "https://example.org/item",
}
URL = "https://example.org/item"
TEXT = "היום אמרה: ״שלום, עולם!״ שינוי של 3.5% ב־AI & ML."
HTML = "<p>היום אמרה: ״<b>שלום</b>, עולם!״ שינוי של 3.5% ב־AI &amp; ML.</p>"
EMAIL = {
    "mode": "email",
    "sender": "me@example.org",
    "kindle": "paper@kindle.com",
    "smtp_host": "mail.example.org",
}


def article_page(body, title="כותרת"):
    return f'<html lang="he"><meta charset="utf-8"><article><h1>{title}</h1>{body}</article></html>'.encode()


class TestPaper(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ETON_NO_TELEMETRY="1")
        env.start()
        self.addCleanup(env.stop)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.path = self.home / "E-Ton.epub"
        self.path.write_bytes(b"test")
        self.now = datetime.now(UTC)

    def run_cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            main(["--home", str(self.home), *args])
        return output.getvalue()

    def test_pages_to_book_and_history(self):
        self.run_cli("init")
        profile = self.home / "profile.json"
        urls = [URL, URL + "?utm_source=ads", URL + "2", URL + "3"]
        profile.write_text(
            json.dumps({"sources": [{**SOURCE, "url": u} for u in urls]})
        )

        def read(url, hosts):
            return article_page(
                "<p>ידיעה חדשה מהצפון</p>" if url.endswith("3") else HTML,
                f"כותרת {urls.index(url)}",
            )

        with patch("eton.sources.fetch", side_effect=read):
            rows = json.loads(self.run_cli("list"))
            self.assertEqual(len(rows), 3)
            self.assertNotIn("content", rows[0])
            ids = [row["id"] for row in reversed(rows)]
            self.run_cli("build", "--date", "2026-12-23", "--select", *ids)
            with self.assertRaisesRegex(ValueError, "already exists"):
                self.run_cli("build", "--date", "2026-12-23")
            with self.assertRaisesRegex(ValueError, "No new"):
                self.run_cli("build", "--date", "2026-12-24")
        folder = self.home / "editions" / "2026-12-23"
        self.assertFalse((folder.parent / "2026-12-24").exists())
        with ZipFile(folder / "E-Ton.epub") as book:
            self.assertIsNone(book.testzip())
            self.assertEqual(book.namelist()[0], "mimetype")
            self.assertEqual(book.getinfo("mimetype").compress_type, ZIP_STORED)
            self.assertEqual(book.read("mimetype"), b"application/epub+zip")
            pages = {
                name: ET.fromstring(book.read(name))
                for name in book.namelist()
                if name.endswith(("xml", "opf", "xhtml"))
            }
            self.assertEqual(
                pages["EPUB/package.opf"]
                .find("{*}spine")
                .get("page-progression-direction"),
                "rtl",
            )
            toc = pages["EPUB/index.xhtml"]
            self.assertEqual(toc.get("dir"), "rtl")
            self.assertIn("יום רביעי, 23 בדצמבר 2026", "".join(toc.itertext()))
            self.assertEqual(
                [el.get("href") for el in toc.findall(".//{*}a")],
                ["a1.xhtml", "a2.xhtml"],
            )
            self.assertEqual(pages["EPUB/a1.xhtml"].find(".//{*}h1").text, "כותרת 3")
            page = pages["EPUB/a2.xhtml"]
            self.assertEqual(page.find(".//{*}article/{*}p").text, TEXT)
            self.assertEqual(page.find(".//{*}a").get("href"), URL + "2")

    def test_local_demo_without_network(self):
        with patch("eton.sources.fetch", side_effect=AssertionError):
            self.run_cli("init", "--demo")
            with self.assertRaises(ValueError):
                self.run_cli("init", "--israel")
            self.run_cli("build")
            self.assertIn("E-Ton.epub", self.run_cli("deliver"))
            self.assertEqual(json.loads(self.run_cli("list")), [])

    def test_no_selection_substitution(self):
        self.run_cli("init", "--demo")
        with self.assertRaisesRegex(ValueError, "Selection"):
            self.run_cli("build", "--select", "unknown")
        self.assertFalse((self.home / "editions").exists())

    def test_publication_time(self):
        for stamp in (self.now - timedelta(days=5), self.now + timedelta(days=1)):
            with self.assertRaises(ValueError):
                check_freshness({"date": stamp.isoformat()}, 24)
        check_freshness({"date": self.now.isoformat()}, 24)
        self.assertEqual(local_date("2026-07-01T22:00:00Z"), "02.07.2026 · 01:00")
        self.assertEqual(local_date("2026-12-01T22:00:00Z"), "02.12.2026 · 00:00")

    def test_israel_six_publishers_saved_without_network(self):
        self.run_cli("init", "--israel")
        args = []
        for i, host in enumerate(
            (
                "www.ynet.co.il",
                "www.themarker.com",
                "www.calcalist.co.il",
                "www.mako.co.il",
                "13tv.co.il",
                "www.c14.co.il",
            )
        ):
            file = self.home / f"clip-{i}.html"
            file.write_bytes(article_page(f"<p>ידיעה מאתר חדשות בישראל {i}</p>"))
            args.extend(
                ["--saved", f"https://{host}/news-politics/article/{i}", str(file)]
            )
        with patch("eton.sources.fetch", side_effect=AssertionError):
            self.run_cli("build", *args)
        rows = json.loads(next(self.home.rglob("articles.json")).read_text())
        self.assertEqual(
            [r["publication"] for r in rows],
            ["ynet", "TheMarker", "כלכליסט", "N12", "חדשות 13", "עכשיו 14"],
        )

    def test_front_page_links_are_never_article_text(self):
        self.run_cli("init", "--israel")
        url = "https://www.mako.co.il/news-politics/Article-123.htm"
        anchor = "כותרת קידום שאינה חלק מהכתבה"
        front = f'<meta charset="utf-8"><a href="{url}">{anchor}</a><a href="https://other.org/Article-a">{anchor}</a><a href="/about">{anchor}</a>'.encode()
        with patch("eton.sources.fetch", return_value=front):
            (item,) = json.loads(self.run_cli("list", "--front-pages", "N12"))
        self.assertEqual(item["url"], url)
        body = f'<p class="ArticleSubtitle_root__a">כותרת משנה</p><div class="ArticleBodyWrapper_root__a">{HTML}<div class="OutbrainRender">פרסומת</div><p>פסקה שנייה.</p></div>'
        with patch("eton.sources.fetch", side_effect=[front, article_page(body)]):
            self.run_cli("build", "--front-pages", "N12", "--select", item["id"])
        with ZipFile(next(self.home.rglob("editions/*/*.epub"))) as z:
            doc = ET.fromstring(z.read("EPUB/a1.xhtml"))
        self.assertEqual(doc.find(".//{*}h1").text, "כותרת")
        self.assertEqual(
            [e.text for e in doc.findall(".//{*}article/{*}p") if not e.get("class")],
            ["כותרת משנה", TEXT, "פסקה שנייה."],
        )
        self.assertNotIn(anchor, "".join(doc.itertext()))

    def test_explicit_url_bypasses_homepage(self):
        self.run_cli("init", "--israel")
        url = "https://www.n12.co.il/news/article/123"
        with patch("eton.sources.fetch", return_value=article_page(HTML)) as request:
            self.run_cli("build", "--urls", url)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[0], url)

    def test_no_substitution_when_article_blocked(self):
        self.run_cli("init", "--israel")
        with (
            patch("eton.sources.fetch", side_effect=ValueError("HTTP 403")),
            self.assertRaisesRegex(ValueError, "No new"),
        ):
            self.run_cli("build", "--urls", "https://13tv.co.il/item/news/123")
        self.assertFalse((self.home / "editions").exists())

    def test_ynet_headline_and_body(self):
        self.run_cli("init", "--israel")
        path = self.home / "page.html"
        path.write_bytes(
            (
                '<html lang="he"><meta charset="utf-8">'
                '<header><h1>ספורט</h1></header>'
                '<div class="authors">'
                '<span itemprop="author"><span itemprop="name">איתמר אייכנר</span></span>'
                '<span itemprop="author"><span itemprop="name">מערכת ONE</span></span>'
                '<span class="infoSeparator">|</span>'
                '<span class="date">עודכן: 21:07</span>'
                "</div>"
                '<article><h1 class="mainTitle">כותרת ראשית אמיתית</h1>'
                '<h2 class="subTitle">כותרת משנה</h2>'
                '<div class="article-body"><div class="text_editor_paragraph">פתיחה<br>נוספת.</div><h2>נושא</h2>'
                + HTML
                + '<div class="originalLaunchDate">פורסם לראשונה: 21:07, 23.12.26</div>'
                + "</div><p>חלק אחר באתר</p></article></html>"
            ).encode()
        )
        self.run_cli(
            "build", "--saved", "https://www.ynet.co.il/sport/article/123", str(path)
        )
        rows = json.loads(next(self.home.rglob("articles.json")).read_text())
        self.assertEqual(rows[0]["title"], "כותרת ראשית אמיתית")
        self.assertEqual(rows[0]["author"], "איתמר אייכנר, מערכת ONE")
        with ZipFile(next(self.home.rglob("editions/*/*.epub"))) as z:
            doc = ET.fromstring(z.read("EPUB/a1.xhtml"))
        self.assertEqual(doc.find(".//{*}h1").text, "כותרת ראשית אמיתית")
        self.assertEqual(
            [e.text for e in doc.findall(".//{*}article/{*}p") if not e.get("class")],
            ["כותרת משנה", "פתיחה נוספת.", TEXT],
        )

    def test_saved_article_page(self):
        source = {
            "name": "חדשות",
            "section": "בארץ",
            "language": "he",
            "url": URL,
            "file": "page.html",
            "selector": ".body",
            "headline_selector": "h3",
        }
        (self.home / "page.html").write_text(
            f"""<meta name="author" content="דניאל"><h1>אתר</h1><h3>כותרת</h3>
        <div class="body"><nav>תפריט</nav><script>ignore me</script>
        <div>פתיחה</div>{HTML}<h2>רקע</h2><blockquote><p>ציטוט</p></blockquote>
        <p class="ad">פרסומת</p>סיום.</div>""",
            encoding="utf-8",
        )
        row = extract(Candidate(source, URL), self.home)
        self.assertEqual((row["title"], row["author"]), ("כותרת", "דניאל"))
        self.assertEqual(
            row["blocks"],
            [
                ("p", "פתיחה"),
                ("p", TEXT),
                ("h2", "רקע"),
                ("p", "ציטוט"),
                ("p", "סיום."),
            ],
        )

    def test_skip_non_hebrew_and_teasers(self):
        for body in (
            "",
            "<p>English text</p>",
            "<p>תקציר…</p>",
            "<p>להמשך הכתבה</p>",
            "<p>חלק מהטקסט.</p><div class='paywall-block'>למנויים</div>",
            "<p>כדי להמשיך לקרוא יש להירשם לאתר</p>",
        ):
            with (
                self.subTest(body=body),
                patch("eton.sources.fetch", return_value=article_page(body)),
                self.assertRaises(ValueError),
            ):
                extract(Candidate(SOURCE, URL), self.home)

    def test_reject_offsite_links_and_unsafe_inputs(self):
        self.run_cli("init", "--israel")
        with patch("eton.sources.fetch", side_effect=AssertionError):
            for url in [
                "file:///tmp/page",
                "https://www.ynet.co.il.other.net/news",
                "https://www.mako.co.il/tv/shows",
                "https://www.c14.co.il/",
            ]:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    self.run_cli("build", "--urls", url)
        with self.assertRaises(ValueError):
            fetch("https://127.0.0.1/", {"127.0.0.1"})

    @patch("eton.delivery.webbrowser.open")
    def test_manual(self, browser):
        send(self.path, {"mode": "manual"}, False)
        browser.assert_not_called()
        send(self.path, {"mode": "manual"}, True)
        browser.assert_called_once_with("https://www.amazon.com/sendtokindle")

    @patch.dict(os.environ, ETON_SMTP_PASSWORD="fixture")
    @patch("eton.delivery.smtplib.SMTP_SSL")
    def test_email(self, smtp):
        send(self.path, EMAIL, False)
        smtp.assert_not_called()
        send(self.path, EMAIL, True)
        connection = smtp.return_value.__enter__.return_value
        message = connection.send_message.call_args.args[0]
        self.assertEqual(message["To"], EMAIL["kindle"])
        self.assertEqual(
            next(message.iter_attachments()).get_payload(decode=True), b"test"
        )
        with self.assertRaisesRegex(ValueError, "already"):
            send(self.path, EMAIL, True)
        connection.send_message.assert_called_once()

    @patch.dict(os.environ, ETON_SMTP_PASSWORD="fixture")
    @patch("eton.delivery.smtplib.SMTP_SSL")
    def test_uncertain_send_is_not_retried(self, smtp):
        smtp.return_value.__enter__.return_value.send_message.side_effect = (
            smtplib.SMTPServerDisconnected()
        )
        with self.assertRaises(smtplib.SMTPServerDisconnected):
            send(self.path, EMAIL, True)
        with self.assertRaisesRegex(ValueError, "uncertain"):
            send(self.path, EMAIL, True)
