# עיתון · E-Ton

עיתון אישי בעברית לקינדל, עם כתבות מקוריות מאתרי חדשות בישראל. הסוכן בוחר את הכתבות ומסדר אותן במדורים. התוכנה במחשב שלך בונה קובץ EPUB ישירות מהטקסט שפרסם המקור, בלי שכתוב, תרגום או תקציר.

**להתחלה עם סוכן** פתחו את התיקייה ובקשו ממנו לקרוא את [SKILL.md](SKILL.md) ולהכין מהדורה. לדוגמה:

> הכן לי עיתון בוקר בעברית עם עד שמונה כתבות על ישראל. תן עדיפות לכלכלה, פוליטיקה ותחבורה ציבורית. שמור את הקובץ במחשב.

E-Ton has no backend, account or model dependency. The portable [skill](SKILL.md) works with agents that can read files and run Python locally. For skill discovery, install the **whole project folder** as `e-ton` in the agent's skills directory. A remote agent may process the metadata it sees. The local CLI sends no content to AI providers. Live editions contact publishers, and optional Kindle delivery involves Amazon and your email provider.

## Try it

Use Python 3.11+ from the repository root. On Windows replace `python3` with `py -3` and `.venv/bin/python` with `.venv\Scripts\python.exe`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m eton --home .e-ton/demo init --demo
.venv/bin/python -m eton --home .e-ton/demo build
```

After dependency installation this demo works offline. It contains excerpts from Israel's Declaration of Independence and Basic Law on Jerusalem. It uses a separate profile, makes no delivery and prints the EPUB path.

## Chrome

The optional Chrome extension runs on macOS and Linux. It works with any local agent that can run the CLI. It uses the Chrome profile where you approve the request, including any existing publisher sessions. It does not require an AI subscription, a remote debugging port or access to your cookies.

**One-time setup**

1. From the checkout, run `.venv/bin/python -m eton chrome-install`. This registers a user-level Chrome Native Messaging host pointing to this checkout and virtual environment. Repeat after moving them.
2. Open `chrome://extensions` in Google Chrome, enable Developer mode, choose **Load unpacked** and select the [chrome](chrome) directory. Pin **E-Ton · עיתון**. Use only a checkout you trust.
3. Run `.venv/bin/python -m eton init --israel` if you do not already have a profile.

**Prepare an edition**

```sh
.venv/bin/python -m eton build --chrome --urls "$ARTICLE_URL" "$SECOND_URL"
```

Click the extension within three minutes. Review the exact URLs in Hebrew, approve once, and allow Chrome access to the listed sites if prompted. Cancel to stop the batch. E-Ton opens temporary background tabs for the approved URLs, reads visible article text, closes its tabs and requests removal of the optional site permissions. Chrome grants site permissions at the origin level. The extension restricts extraction to the requested URLs and its own new tabs. If Chrome crashes, check site access under extension details.

The extension sends plain text and article metadata through Chrome Native Messaging and a temporary local Unix socket. E-Ton never writes intermediate page files. Chrome may keep its usual cache and browsing history. Only the EPUB and local index remain in the edition directory. Each batch requires a new approval regardless of schedule. Kindle delivery is separate. To uninstall, remove the extension in Chrome and run `.venv/bin/python -m eton chrome-remove`.

Chrome mode takes individual URLs from the configured Israeli publishers. Select links using your agent or supply them directly. Redirected pages, login screens and incomplete pages can be skipped. No automatic fallback to direct requests occurs on denial or failure. The article limit applies before opening tabs. A failed page may leave a shorter edition. Front-page discovery with `list --front-pages` uses the regular HTTP client.

## Profile

The [Israeli preset](examples/israel.json) includes **ynet, TheMarker, כלכליסט, N12, חדשות 13 and עכשיו 14**. It defines publisher domains, sections and extraction settings. Each story comes from an individual article page or an authorized saved HTML copy. The agent can select links through a publisher-scoped search. A front page supplies candidate links only.

```sh
.venv/bin/python -m eton init --israel
.venv/bin/python -m eton list --front-pages N12
```

For a specific edition, replace the variables below with the original HTTPS article URLs and paths. Pick one build command per issue. The saved-page option can be repeated or combined with live URLs.

```sh
.venv/bin/python -m eton build --urls "$ARTICLE_URL" "$SECOND_URL"
.venv/bin/python -m eton build --saved "$ARTICLE_URL" "/path/to/article.html"
.venv/bin/python -m eton build --front-pages N12 --select "$FIRST_ID" "$SECOND_ID"
```

`--urls` fetches only the supplied article pages. `--saved` parses the file locally without contacting the site. `--front-pages` discovers links using the requested publisher names and path patterns. Without `--select` it takes turns across publishers in page order until the issue is full or the request limit is reached. If the selection changes between listing and building, use individual URLs.

**Access varies by publisher.** The domain list grants no license. Check permitted personal copying and automation before fetching or saving. See the terms for [ynet](https://www.ynet.co.il/article/bkswwa3sn), [TheMarker](https://www.themarker.com/misc/site-policy) and [Channel 14](https://www.c14.co.il/תנאי-שימוש). The regular HTTP client does not execute page scripts. Chrome mode renders the page normally. Neither mode signs in or bypasses access controls. In local tests N12 served a readable article. Calcalist and News 13 returned HTTP 403. Support for a domain does not guarantee that a particular page can be imported.

Edit `~/.e-ton/profile.json` or ask the agent to change preferences. Use `init` for an empty custom profile. Existing profiles are never overwritten. To migrate an old preset, copy the new `publishers` and `sources` fields from the example, retaining other preferences and history.

- `interests` guides agent selection. `schedule` records a preference. `max_articles` caps each edition at 1–100 articles, with eight in the preset.
- `max_age_hours` filters known publication times on live publisher pages, defaulting to 36. Set it to 0 to disable the window. Undated stories need a separate freshness check. Explicit saved pages are exempt.
- `language` defaults to `he`. Hebrew issues use a right-to-left spine, Hebrew navigation and Jerusalem time. Text must be predominantly Hebrew unless a source overrides the language.
- `publishers` defines each homepage, trusted host aliases and article path markers for discovery. For fixed inputs use `sources` entries with `name`, `section`, `url` and optionally `file` relative to the profile. Bare `build` uses those fixed inputs. See the [offline profile](examples/profile.json).
- The importer looks for a publisher-specific body or unique semantic article container. Set a precise CSS `selector` to require a specific container. Optional `headline_selector`, `lead_selector` and `author_selector` locate text elsewhere on the page.

E-Ton retains the original wording, normalizes whitespace and removes markup, navigation, images and common ad elements. The linked table of contents includes source credits, author and publication date when available. Detected paywalls and truncated previews are skipped. Check new page layouts for omissions. A successful extraction alone cannot prove the publisher supplied the entire article.

Each build archives `E-Ton.epub` and `articles.json` under `~/.e-ton/editions/YYYY-MM-DD/`. History skips previously included URLs and matching body text. The date follows Israel time. One edition per day is allowed in each profile. No usable articles means no issue. Use `--home PATH` before the command for another profile.

## Delivery

- `{"mode":"local"}` keeps the EPUB on the machine.
- `{"mode":"manual"}` opens [Send to Kindle](https://www.amazon.com/sendtokindle) on confirmation. Choose the printed EPUB path in the upload dialog.
- For email, approve your sender in Amazon's Personal Document Settings. Use a mail provider that supports SMTP over TLS and set the profile's `delivery` field as below. Supply `ETON_SMTP_PASSWORD` through the local process environment, outside the repository and agent conversation. Use an app password if required. The optional `username` defaults to the sender.

```json
{
  "mode": "email",
  "sender": "your-address@example.org",
  "kindle": "your-device@kindle.com",
  "smtp_host": "smtp.example.org",
  "port": 465
}
```

```sh
.venv/bin/python -m eton deliver
.venv/bin/python -m eton deliver --confirm
```

The first command previews. Only the second performs the handoff. Use `deliver --date YYYY-MM-DD` for an existing edition. A `.sent` marker records SMTP acceptance. If a connection fails during sending, check delivery before manually clearing the `.sending` marker. Never blindly retry. Confirm arrival on the Kindle separately.

## Scheduling

For editorial selection, use an agent that supports scheduled local runs. Give it this project as its working directory and the following instruction at the reader's chosen Israel time.

> קרא את SKILL.md, בחר כתבות חדשות לפי הפרופיל המקומי, הכן את עיתון הבוקר ושמור אותו במחשב.

For unattended direct HTTP selection without an agent, a local scheduler such as cron can run the following command for publishers permitting automated use. This example assumes the machine uses Israel time and is awake at 07:00. Replace the path with your checkout.

```cron
0 7 * * * cd /absolute/path/to/e-ton && .venv/bin/python -m eton build --front-pages N12
```

For an explicitly authorized email schedule append ` && .venv/bin/python -m eton deliver --confirm` to the build command and provision the environment secret securely for that job. No background jobs are installed by E-Ton.

## Verification

Run `.venv/bin/python -m unittest discover -s tests -v` offline. Use [EPUBCheck](https://github.com/w3c/epubcheck) to independently validate an edition.


For the optional Chrome integration test, install Playwright in the test virtual environment and run `.venv/bin/python -m playwright install chromium` followed by `.venv/bin/python -m tests.chrome_e2e`. Set `ETON_TEST_CHROME` to an existing Chrome for Testing executable if needed. This test uses a disposable browser profile and simulated article HTML. It pre-grants the test origin because headless Chrome cannot show the native site permission dialog.
