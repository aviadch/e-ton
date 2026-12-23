"""Write a reflowable EPUB 3 with a visible, navigable front page."""

from datetime import UTC, date, datetime
from html import escape
from itertools import groupby
from uuid import uuid4
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .locale import issue_label, local_date

CSS = """
body { margin: 4%; font-family: serif; line-height: 1.5; }
h1,h2,h3 { line-height: 1.18; page-break-after: avoid; }
h1 { font-size: 1.85em; margin: .5em 0; }
h2 { font-size: 1.22em; }
p { margin: .65em 0; }
a { color: inherit; }
.masthead { text-align: center; border-top: .25em solid; border-bottom: .1em solid; }
.masthead h1 { font-size: 2.6em; margin: .2em auto; }
.label, .credit, .links { font-family: sans-serif; font-size: .8em; }
.label { font-weight: bold; letter-spacing: .05em; }
.credit { margin-bottom: 1.6em; }
ol { list-style: none; padding: 0; }
li { margin-bottom: 1em; }
.section { display: block; font-size: 1.22em; font-weight: bold; border-bottom: .08em solid; padding-bottom: .35em; }
.headline { font-weight: bold; font-size: 1.14em; text-decoration: none; }
.headline .credit { display: block; font-weight: normal; margin-top: .25em; }
.links { border-top: .08em solid; padding-top: .8em; margin-top: 2em; }
"""


def direction(language):
    return (
        "rtl"
        if language.lower().split("-")[0] in ("ar", "he", "fa", "ur", "yi")
        else "ltr"
    )


def document(title, lang, body):
    return f'''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"
 xml:lang="{lang}" lang="{lang}" dir="{direction(lang)}">
<head><title>{escape(title)}</title><link rel="stylesheet" type="text/css" href="paper.css"/></head>
<body>{body}</body></html>'''


def make_book(path, articles, lang, issue):
    hebrew = lang.lower().split("-")[0] == "he"
    label = issue_label(date.fromisoformat(issue)) if hebrew else issue
    masthead = "עיתון" if hebrew else "E-Ton"
    title = f"{masthead} · {label}"
    contents = "תוכן העניינים" if hebrew else "Contents"
    source = "לכתבה המקורית" if hebrew else "Original article"
    pages = {}
    toc = []
    manifest = []
    spine = []
    # Stable sort keeps the agent's chosen order within each section.
    sections = list(dict.fromkeys(a["section"] for a in articles))
    ordered = sorted(articles, key=lambda a: sections.index(a["section"]))
    for section, group in groupby(ordered, key=lambda a: a["section"]):
        toc.append(f'<li><span class="section">{escape(section)}</span><ol>')
        for article in group:
            idx = f"a{len(pages) + 1}"
            file = f"{idx}.xhtml"
            language = article["language"]
            headline = escape(article["title"])
            credit = " · ".join(
                escape(
                    local_date(article[field])
                    if hebrew and field == "date"
                    else article[field]
                )
                for field in ("publication", "author", "date")
                if article[field]
            )
            toc.append(f'''<li dir="{direction(language)}" xml:lang="{language}">
<a class="headline" href="{file}">{headline}<span class="credit">{credit}</span></a></li>''')
            paragraphs = "".join(
                f"<{tag}>{escape(value)}</{tag}>" for tag, value in article["blocks"]
            )
            body = f'''<article><header><p class="label">{escape(section)}</p>
<h1>{headline}</h1><p class="credit">{credit}</p></header>{paragraphs}
<p class="links" dir="{direction(lang)}" xml:lang="{lang}"><a href="{escape(article["url"])}">{source}</a>
 · <a href="index.xhtml">{contents}</a></p></article>'''
            pages[file] = document(article["title"], language, body)
            manifest.append(
                f'<item id="{idx}" href="{file}" media-type="application/xhtml+xml"/>'
            )
            spine.append(f'<itemref idref="{idx}"/>')
        toc.append("</ol></li>")
    pages["index.xhtml"] = document(
        title,
        lang,
        f'''<header class="masthead"><h1>{masthead}</h1>
<p class="label">{escape(label)}</p></header><nav epub:type="toc" aria-label="{contents}">
<ol>{"".join(toc)}</ol></nav>''',
    )
    pages[
        "package.opf"
    ] = f'''<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">urn:uuid:{uuid4()}</dc:identifier>
<dc:title>{escape(title)}</dc:title><dc:language>{lang}</dc:language>
<meta property="dcterms:modified">{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}</meta>
</metadata><manifest><item id="nav" href="index.xhtml" properties="nav" media-type="application/xhtml+xml"/>
<item id="css" href="paper.css" media-type="text/css"/>{"".join(manifest)}</manifest>
<spine page-progression-direction="{direction(lang)}"><itemref idref="nav"/>{"".join(spine)}</spine></package>'''
    container = """<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        book.writestr("META-INF/container.xml", container)
        book.writestr("EPUB/paper.css", CSS)
        for name, markup in pages.items():
            ElementTree.fromstring(markup)
            book.writestr("EPUB/" + name, markup)
