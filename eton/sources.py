"""Read original articles from individual HTTPS pages and saved HTML."""

import ipaddress
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup, Comment, NavigableString

from .locale import is_hebrew, timestamp

LIMIT = 5_000_000
ERRORS = (ValueError, OSError)


def key(value):
    return sha256(value.encode()).hexdigest()


def clean(value):
    return " ".join(value.split())


def public_url(url):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.port not in (None, 443)
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("Expected an HTTPS URL without credentials")
    return parts


def fetch(url, hosts):
    for _ in range(5):
        host = public_url(url).hostname
        if host not in hosts:
            raise ValueError(f"Unapproved source host: {host}")
        for addr in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
            if not ipaddress.ip_address(addr[4][0]).is_global:
                raise ValueError("Refusing a non-public address")
        with requests.Session() as client:
            client.trust_env = False  # Never forward .netrc credentials to a source.
            client.headers["User-Agent"] = "E-Ton/1.0 (personal EPUB reader)"
            try:
                with client.get(
                    url, stream=True, timeout=(5, 15), allow_redirects=False
                ) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["Location"])
                        continue
                    if response.status_code != 200:
                        raise ValueError(f"Source returned HTTP {response.status_code}")
                    body = bytearray()
                    for chunk in response.iter_content(65536):
                        body.extend(chunk)
                        if len(body) > LIMIT:
                            raise ValueError("Source exceeds 5 MB")
                    return bytes(body)
            except requests.RequestException as exc:
                raise ValueError(f"Request failed ({type(exc).__name__})") from None
    raise ValueError("Too many redirects")


@dataclass
class Candidate:
    source: dict
    url: str
    title: str = ""
    author: str = ""
    date: str = ""

    @property
    def id(self):
        parts = public_url(self.url)
        query = "&".join(
            v
            for v in parts.query.split("&")
            if not v.lower().startswith(("utm_", "fbclid=", "gclid="))
        )
        return key(urlunsplit(("https", parts.hostname, parts.path, query, "")))[:20]

    def metadata(self):
        return {
            "id": self.id,
            "title": self.title,
            "publication": self.source["name"],
            "section": self.source["section"],
            "author": self.author,
            "date": self.date,
            "url": self.url,
        }


def hosts_for(source):
    root = public_url(source.get("homepage") or source["url"]).hostname
    return {root, *source.get("hosts", [])}


def article_source(profile, url, file=None):
    parts = public_url(url)
    for publisher in profile.get("publishers", []):
        if parts.hostname not in hosts_for(publisher):
            continue
        if parts.hostname == "www.mako.co.il" and not parts.path.startswith("/news-"):
            raise ValueError("Only N12 news articles can use the Mako host")
        if parts.path in ("", "/", urlsplit(publisher["homepage"]).path):
            raise ValueError("Supply a specific article, not a front page")
        source = {**publisher, "url": url}
        if file:
            source["file"] = file
        return source
    raise ValueError(f"Publisher not in reader profile: {parts.hostname}")


def front_page(publisher):
    """Collect candidate links only. Article text always comes from a separate page."""
    root = publisher["homepage"]
    hosts = hosts_for(publisher)
    page = BeautifulSoup(fetch(root, hosts), "html.parser")
    for anchor in page.select("a[href]"):
        url = urljoin(root, anchor["href"]).split("#")[0]
        paths = publisher.get("article_paths", [])
        if paths and not any(part in urlsplit(url).path.lower() for part in paths):
            continue
        title = text_of(anchor.find(["h1", "h2", "h3", "h4"]) or anchor)
        if len(title) < 15 or not is_hebrew(title):
            continue
        try:
            source = article_source({"publishers": [publisher]}, url)
        except ValueError:
            continue
        yield {**source, "title": title}


def discover(sources, seen):
    found = {}
    for source in sources:
        item = Candidate(
            source,
            source["url"],
            source.get("title", ""),
            source.get("author", ""),
            source.get("date", ""),
        )
        if item.id not in seen:
            found.setdefault(item.id, item)
    return found


def check_freshness(article, hours):
    published = timestamp(article["date"])
    if hours and published:
        now = datetime.now(UTC)
        if not now - timedelta(hours=hours) <= published <= now + timedelta(minutes=10):
            raise ValueError("Publication date outside the edition window")


def text_of(node):
    return clean(node.get_text()) if node else ""


def text_blocks(body, title):
    """Keep inline punctuation adjacent and retain prose outside paragraph tags."""
    blocks = []
    pending = []
    boundaries = {
        "p",
        "div",
        "ul",
        "ol",
        "li",
        "blockquote",
        "pre",
        "header",
        "section",
        "article",
        "figure",
        "figcaption",
        "tr",
        "td",
        "th",
        "main",
    }

    def flush():
        value = clean("".join(pending))
        if value:
            blocks.append(("p", value))
        pending.clear()

    def visit(node):
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            pending.append(str(node))
            return
        if node.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            flush()
            value = text_of(node)
            if value and not (node.name == "h1" and value == title):
                blocks.append(("h2", value))
            return
        if node.name in boundaries:
            flush()
        for child in node.children:
            visit(child)
        if node.name in boundaries:
            flush()

    visit(body)
    flush()
    return blocks


def extract(item, profile_dir):
    source = item.source
    if "file" in source:
        path = profile_dir / source["file"]
        if path.stat().st_size > LIMIT:
            raise ValueError("Saved page exceeds 5 MB")
        raw = path.read_bytes()
    else:
        raw = fetch(item.url, hosts_for(source))
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass  # Let BeautifulSoup detect legacy page encodings.
    page = BeautifulSoup(raw, "html.parser")
    if "\ufffd" in page.get_text():
        raise ValueError("Damaged text encoding")
    if page.select_one(
        '[data-paywall="locked"],.paywall-block,.paywall-overlay,[itemprop="articleBody"][hidden]'
    ):
        raise ValueError("Article is gated")
    selector = source.get("selector")
    rules = (
        [selector]
        if selector
        else [
            source.get("body_selector"),
            '[itemprop="articleBody"]',
            ".article-body",
            ".article-content",
            "article",
        ]
    )
    for rule in filter(None, rules):
        matches = page.select(rule)
        if len(matches) == 1:
            body = matches[0]
            break
    else:
        raise ValueError("No unique article body. Set a precise CSS selector")

    def selected(field):
        if not source.get(field):
            return ""
        return text_of(page.select_one(source[field]))

    def selected_list(field):
        if not source.get(field):
            return ""
        values = []
        for match in page.select(source[field]):
            value = text_of(match)
            if value and value not in values:
                values.append(value)
        return ", ".join(values)

    def meta(name):
        el = page.find("meta", attrs={"name": name}) or page.find("meta", property=name)
        return clean(el.get("content", "")) if el else ""

    article = body.find_parent("article") or body
    title = (
        selected("headline_selector")
        or text_of(article.find("h1"))
        or text_of(page.find("h1"))
        or meta("og:title")
        or (item.title if "homepage" not in source else "")
    )
    author = (
        selected_list("author_selector")
        or meta("author")
        or text_of(article.select_one('[rel="author"], [itemprop="author"], .byline'))
        or item.author
    )
    stamp = article.find("time")
    date = (
        meta("article:published_time")
        or (stamp.get("datetime") or text_of(stamp) if stamp else "")
        or item.date
    )
    if not title:
        raise ValueError("Missing original headline")

    lead = selected("lead_selector")
    for el in body.select(
        "script,style,noscript,iframe,nav,aside,footer,form,button,[hidden],"
        "[aria-hidden=true],.advertisement,.ad,.related,.share,.byline,[rel=author],.wp-caption,.sharedaddy,"
        "figure,[class*=Outbrain],.comments,.recommendations,.social-share,.originalLaunchDate"
    ):
        el.decompose()
    if (
        stamp
        and stamp.find_parent("header")
        and any(parent is body for parent in stamp.parents)
    ):
        stamp.decompose()
    for br in body.find_all("br"):
        br.replace_with(" ")
    blocks = text_blocks(body, title)
    return finish_article(item, title, author, date, lead, blocks)


def chrome_article(item, row):
    """Validate browser input before creating XHTML or writing local history."""
    if row.get("error"):
        reason = row["error"]
        if reason not in (
            "body",
            "headline",
            "empty",
            "redirect",
            "gated",
            "timeout",
            "unavailable",
        ):
            reason = "unavailable"
        raise ValueError(f"Chrome could not read a complete visible article ({reason})")
    fields = [row.get(k, "") for k in ("title", "author", "date", "lead")]
    blocks = row.get("blocks")
    if not isinstance(blocks, list) or not all(isinstance(v, str) for v in fields):
        raise ValueError("Invalid Chrome article")
    for block in blocks:
        if (
            not isinstance(block, list)
            or len(block) != 2
            or block[0] not in ("p", "h2")
            or not isinstance(block[1], str)
        ):
            raise ValueError("Invalid Chrome article block")
    title, author, date, lead = map(clean, fields)
    if not title:
        raise ValueError("Missing original headline")
    return finish_article(
        item,
        title,
        author,
        date,
        lead,
        [(tag, clean(v)) for tag, v in blocks if v.strip()],
    )


def finish_article(item, title, author, date, lead, blocks):
    source = item.source
    if not blocks or not any(tag == "p" and value != lead for tag, value in blocks):
        raise ValueError("No readable paragraphs")
    if (
        blocks[-1][1]
        .lower()
        .endswith(
            (
                "…",
                "...",
                "read more",
                "continue reading",
                "subscribe to continue",
                "להמשך קריאה",
                "לכתבה המלאה",
                "להמשך הכתבה",
                "קראו עוד",
            )
        )
    ):
        raise ValueError("Possible truncated article")
    if any(
        marker in value.lower()
        for _, value in blocks
        for marker in (
            "הכתבה המלאה למנויים",
            "המשך הכתבה למנויים",
            "כדי להמשיך לקרוא",
            "subscribe to read",
            "sign in to continue",
        )
    ):
        raise ValueError("Subscription prompt in article")
    if lead and lead != title and not any(value == lead for _, value in blocks):
        blocks.insert(0, ("p", lead))
    original = " ".join(value for _, value in blocks)
    if source["language"].lower().split("-")[0] == "he" and not is_hebrew(original):
        raise ValueError("Article is not predominantly Hebrew")
    return {
        **item.metadata(),
        "title": title,
        "author": author,
        "date": date,
        "language": source["language"],
        "blocks": blocks,
        "digest": key(original),
    }
