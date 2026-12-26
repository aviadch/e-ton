# עיתון · E-Ton

עיתון אישי בעברית לקינדל, עם כתבות מקוריות מאתרי חדשות בישראל. הסוכן בוחר את הכתבות ומסדר אותן במדורים. התוכנה במחשב שלך בונה קובץ EPUB ישירות מהטקסט שפרסם המקור, בלי שכתוב, תרגום או תקציר.

**להתחלה עם סוכן** פתחו את התיקייה ובקשו ממנו לקרוא את [SKILL.md](SKILL.md) ולהכין מהדורה. לדוגמה:

> הכן לי עיתון בוקר בעברית עם עד שמונה כתבות על ישראל. תן עדיפות לכלכלה, פוליטיקה ותחבורה ציבורית. שמור את הקובץ במחשב.

E-Ton has no account, content backend or model dependency. The portable [skill](SKILL.md) works with agents that can read files and run Python locally. For skill discovery, install the **whole project folder** as `e-ton` in the agent's skills directory. A remote agent may process the metadata it sees. The local CLI sends no content to AI providers. Live editions contact publishers, optional Kindle delivery involves Amazon and your email provider, and opt-out [anonymous usage telemetry](#telemetry) reports aggregate usage counts when configured.

## Set up in the terminal

On an Apple Silicon Mac, one command installs E-Ton and asks everything it needs, in Hebrew:

```sh
curl -fsSL https://e-ton.netlify.app/install.sh | bash
```

It covers the same choices as the website: sources, article count, topics, schedule and delivery. For Kindle email it links to the Amazon and provider pages, hides the App Password while you type, checks the login and stores it in Keychain. Nothing is saved until you approve the summary, and Ctrl+C before that leaves no settings behind. It then offers to add an `eton` command and to build the first edition.

- **Keys** — arrows move, Space marks, Enter continues, Esc returns to the previous question and Ctrl+O opens the page a question refers to.
- **Later** — run `eton` for a menu that builds, shows or sends today's edition and cancels the schedule. Every [command below](#try-it) also works as `eton <command>`, for example `eton schedule status`. Adding the command writes `~/.local/bin/eton` and, if needed, one `PATH` line to `.zshrc` or `.bash_profile`, only after you agree.
- **Already used the website?** — choose the settings file option and drag `E-Ton.settings.json` into the window. Without a file, press Ctrl+O there to open the [settings page](https://e-ton.netlify.app/settings).
- **From a checkout** — run `.venv/bin/python -m eton setup`. Linux and Windows offer local files and manual upload. Scheduling and email setup there use the commands below.
- **Hebrew order** — E-Ton detects terminals that do not reorder Hebrew, such as VS Code and Ghostty. If words still look reversed, press R in any menu.
- **Screen readers and basic terminals** — `eton setup --plain` asks numbered questions without redrawing the screen.

## Hebrew onboarding for Mac

Open the [settings page](https://e-ton.netlify.app/settings), select sources and delivery preferences, and download `E-Ton.settings.json`. The file includes the sender and Kindle addresses for email delivery. Keep it private. The wizard has no backend, analytics, persistent browser storage or password field. Refreshing clears the form. Links to Amazon and email providers open their own websites.

1. Install the app on an Apple Silicon Mac with [either method](#installing-without-notarization). The quickest is one Terminal command, which continues to setup in the same window.
2. In the terminal, or on the first launch of the app, choose the settings file. Without one, use the button that opens the settings page, download the file and return to the window. Check the publishers, schedule and destination before confirming. The importer accepts preset names and known provider domains only. It uses the bundled publisher definitions and SMTP endpoints. New profiles have telemetry disabled.
3. For email delivery, complete the [Amazon and provider steps](#automated-send-to-kindle-setup-5-minute-onboarding). Enter the App Password in the Mac app. It checks SMTP login before saving a new password to Keychain. An existing password for that account is reused. No test message is sent.
4. Choose whether to build today's edition. The app reveals it in Finder and asks separately before a manual handoff. A recurring email schedule requires explicit approval during setup and uses local Mac time. Keep the app in Applications. Reopen it to build an edition, find the archive or remove a schedule.

This importer is for first setup. If a reader profile already exists, the app opens it and leaves its preferences intact. Use the [profile instructions](#profile) to edit an existing reader. Topic choices guide agent curation. The built-in scheduler rotates through publisher front pages in page order. The Chrome extension remains optional and separate.

### Installing without notarization

E-Ton is ad-hoc signed and not yet notarized by Apple, so macOS blocks the first launch of a copy downloaded with a browser. Until the project has an Apple Developer account, there are two ways to install it. Neither turns Gatekeeper off or changes how other apps are checked.

- **Terminal command** — run the line below. The [script](web/public/install.sh) downloads the same `E-Ton.dmg` over HTTPS, checks that the app is intact and copies it to Applications. New readers continue to [setup in the terminal](#set-up-in-the-terminal). After an update, or without an interactive terminal, the app opens instead. It does not use `sudo`. Browsers mark downloads as quarantined and `curl` does not, so the first launch is not blocked. Run it again to update. Close E-Ton first. Append `-s -- ~/Applications` to install for one user only.

  ```sh
  curl -fsSL https://e-ton.netlify.app/install.sh | bash
  ```

  macOS 26.4 and later may show [Possible malware, Paste blocked](https://support.apple.com/127377) when someone who rarely uses Terminal pastes a command from a website. Compare the command with the one above before choosing **Paste Anyway**.
- **Disk image** — open `E-Ton.dmg`, drag E-Ton into Applications and open it once. After macOS blocks it, go to **System Settings → Privacy & Security** and click [**Open Anyway**](https://support.apple.com/102445). This is needed once per downloaded version. Managed Macs may not allow it.

The script's check catches damaged downloads. It does not prove who published the app. That depends on the website's HTTPS connection until the app is signed with a Developer ID.

### Building the installer and website

On an Apple Silicon Mac with Python 3.11+, Node 22 and the macOS command line tools, run from the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r macos/requirements.txt
macos/build.sh
npm --prefix web ci
npm --prefix web run build
npm --prefix web run offline
```

The app runs only on the macOS versions its Python supports. Homebrew and pyenv builds of Python target the Mac they were built on, so `macos/build.sh` stops if the app would need anything newer than macOS 13. For a build to publish, create the environment with Python from [python.org](https://www.python.org/downloads/macos/) or [python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases) and pass it as `PYTHON=/path/to/env/bin/python macos/build.sh`.

The Mac build creates `dist/E-Ton.app`, a disk image and a sample EPUB from historical excerpts. It stages the downloads in `web/public`. Run the Mac build before the web build to include both downloads. `install.sh` always fetches the disk image from the production site, so publish both together. Missing artifacts are omitted from the UI. Use `npm --prefix web run dev` for local web development.

- **Static hosting** — use the contents of `web/dist` including `_headers`, at the root of a domain. The host must serve `settings.html` at `/settings`, as Netlify does. The development site uses Netlify direct uploads. After rebuilding both the Mac app and the static site, publish with `netlify deploy --site e-ton --prod --no-build --dir web/dist`. A Git push alone does not publish the downloads. For a production release, sign the app with Developer ID and notarize and staple the disk image before staging it for the web build.
- **Local use** — open `dist/onboarding/index.html` directly in a browser. Keep its adjacent downloads in place. Only the static build is intended for hosting.
- **Browser verification** — after both web builds, install Playwright in the virtual environment and run `ETON_TEST_CHANNEL=chrome .venv/bin/python -m tests.onboarding_e2e` with Google Chrome installed. The test uses a temporary profile and locally intercepted requests. It never installs a real schedule or sends email.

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

E-Ton supports three delivery modes in `~/.e-ton/profile.json`:

- `{"mode":"local"}` — keeps the EPUB on your computer (default).
- `{"mode":"manual"}` — opens [Send to Kindle](https://www.amazon.com/sendtokindle) in your browser on confirmation so you can upload the printed EPUB path.
- `{"mode":"email"}` — sends the EPUB automatically to your `@kindle.com` address via SMTP (works unattended on a schedule).

### Automated Send-to-Kindle setup (5-minute onboarding)

You can print this checklist anytime with `.venv/bin/python -m eton deliver --guide`.

#### Step 1: Approve your sender email in Amazon (one-time)

1. Open [Amazon Manage Your Content and Devices](https://www.amazon.com/mycd) and sign in.
2. Open the **Preferences** tab and expand **Personal Document Settings**.
3. Under **Send-to-Kindle E-Mail Settings**, copy your Kindle address (ends in `@kindle.com`).
4. Under **Approved Personal Document E-mail List**, click **Add a new approved e-mail address** and add the email address you will send from. *(Amazon silently drops emails from unapproved addresses.)*

#### Step 2: Create an Email App Password (one-time)

Most mail providers block regular account passwords for SMTP. Generate an App Password for E-Ton:

| Provider | Where to create an App Password | SMTP settings (auto-detected) |
|---|---|---|
| **Gmail** | Turn on 2-Step Verification, then open [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) and create one named `E-Ton` (16-character code). | `smtp.gmail.com:465` (SSL) |
| **iCloud Mail** | Open [account.apple.com](https://account.apple.com) → **Sign-In and Security** → **App-Specific Passwords** → generate one for `E-Ton`. | `smtp.mail.me.com:587` (STARTTLS) |
| **Fastmail** | Open [app.fastmail.com/settings/security/apps](https://app.fastmail.com/settings/security/apps) → **New app password** with SMTP access. | `smtp.fastmail.com:465` (SSL) |
| **Custom SMTP** | Use your provider's SMTP host, port (`465` SSL or `587` STARTTLS), and SMTP password. | Entered during setup |

#### Step 3: Run the guided setup wizard

```sh
.venv/bin/python -m eton deliver --setup
```

The wizard walks through each step interactively:
1. Prompts for your approved sender email and `@kindle.com` address (auto-detects Gmail/iCloud/Fastmail/Outlook SMTP settings).
2. Prompts (hidden) for your App Password and saves it to **macOS Keychain** (`org.eton.smtp`) — never in `profile.json`, scripts, or shell history.
3. Tests the SMTP login live without sending an email (and shows provider-specific help if login fails).
4. On macOS, offers to install the automatic daily `launchd` schedule right away.

> **Non-macOS or scripting:** Pass flags directly (`deliver --setup --sender ... --kindle ...`, plus `--smtp-host`/`--port`/`--security` for custom domains), store the password in `ETON_SMTP_PASSWORD` (outside the repository and agent chats), and verify with `deliver --test`. On macOS you can update or clear the Keychain password anytime with `deliver --set-password` / `deliver --clear-password`.

#### Step 4: Send or preview manually

```sh
.venv/bin/python -m eton deliver
.venv/bin/python -m eton deliver --confirm
```

The first command previews. Only the second performs the handoff. Use `deliver --date YYYY-MM-DD` for an existing edition. A `.sent` marker records SMTP acceptance. If a connection fails during sending, check delivery before manually clearing the `.sending` marker. Never blindly retry.

**Troubleshooting:**
- **SMTP login rejected:** Make sure you used an **App Password** (not your normal Gmail/Apple password) and that 2-Step Verification is turned on.
- **SMTP succeeded, but book never arrived on Kindle:** Confirm the exact sender address is listed under Amazon's **Approved Personal Document E-mail List**, check your sender inbox for any Amazon verification email, and ensure your Kindle is connected to Wi-Fi.

## Scheduling

On **macOS**, E-Ton installs a user-level `launchd` LaunchAgent (`~/Library/LaunchAgents/org.eton.schedule.plist`). Unlike `cron`, `launchd` automatically runs a missed edition as soon as your Mac wakes from sleep and waits up to 30 seconds for Wi-Fi before building and sending.

If you didn't enable scheduling during `deliver --setup`, run:

```sh
.venv/bin/python -m eton schedule install --time 07:00 --days daily --deliver
.venv/bin/python -m eton schedule status
```

To test a full build + Kindle delivery right now, or remove the schedule later:

```sh
.venv/bin/python -m eton schedule run --deliver
.venv/bin/python -m eton schedule remove
```

- `--days` accepts `daily`, `weekdays` (Mon–Fri), `sun-thu`, `sun-fri`, or comma-separated day names (`sun,tue,thu`).
- `--front-pages NAME ...` limits the scheduled run to specific publishers (defaults to all publishers in your profile, or fixed `sources` if configured).
- Omit `--deliver` to build locally without emailing. Passing `--deliver` requires email delivery and a stored Keychain password (or `ETON_SMTP_PASSWORD`).
- Logs are written to `~/.e-ton/schedule.log`. `schedule run` is idempotent: it skips rebuilding if today's edition already exists, skips resending if `.sent` exists, and never retries an uncertain `.sending` marker.

For editorial selection, use an agent that supports scheduled local runs. Give it this project as its working directory and the following instruction at the reader's chosen Israel time.

> קרא את SKILL.md, בחר כתבות חדשות לפי הפרופיל המקומי, הכן את עיתון הבוקר ושמור אותו במחשב.

On **Linux** (or for manual `cron` setup), run the idempotent command at your chosen time:

```cron
0 7 * * * cd /absolute/path/to/e-ton && .venv/bin/python -m eton schedule run --front-pages N12 --deliver
```

## Telemetry

When a PostHog project key is configured, E-Ton sends lightweight anonymous usage events to understand general usage (for example, active install counts, which preset publishers are picked, and which input or delivery modes people use).

- **What is sent:** a random local install UUID (`~/.e-ton/telemetry-id`), command event name, preset publisher names (custom publishers are recorded only as `"custom"`), article and skip counts, input/delivery mode, language code, and OS/Python minor version.
- **What is never sent:** URLs, headlines, article text, interests, custom publisher names or domains, email or Kindle addresses, file paths, or IP addresses (`$ip` is nulled and GeoIP/person profiles are disabled).
- **Demo mode is always offline:** `init --demo` sets `"telemetry": false` and sends nothing.
- **Opt out anytime:**

```sh
.venv/bin/python -m eton telemetry status
.venv/bin/python -m eton telemetry off
```

You can also set `"telemetry": false` in `~/.e-ton/profile.json` or export `ETON_NO_TELEMETRY=1` or `DO_NOT_TRACK=1`. Turning telemetry off removes `~/.e-ton/telemetry-id`.

**Maintainer setup:** copy `.env.example` to `.env` and set `ETON_TELEMETRY_KEY` to your PostHog Project API key (`phc_...`). `ETON_TELEMETRY_HOST` is optional. Environment variables with the same names take priority. Git ignores `.env`, and the Mac build does not include it, so clones and the packaged app send no telemetry unless a key is configured. In PostHog project settings, also enable **Discard client IP data**.

## Verification

Run `.venv/bin/python -m unittest discover -s tests -v` offline. Use [EPUBCheck](https://github.com/w3c/epubcheck) to independently validate an edition.


For the optional Chrome integration test, install Playwright in the test virtual environment and run `.venv/bin/python -m playwright install chromium` followed by `.venv/bin/python -m tests.chrome_e2e`. Set `ETON_TEST_CHROME` to an existing Chrome for Testing executable if needed. This test uses a disposable browser profile and simulated article HTML. It pre-grants the test origin because headless Chrome cannot show the native site permission dialog.

### Visual PR verification (screenshots & GIFs)

Every pull request must include visual verification proof (screenshots and/or animated GIFs) demonstrating that the changes work. Run the local verification suite before opening or updating a PR:

```sh
npm --prefix web run build && npm --prefix web run offline
.venv/bin/python -m tests.visual_verify
.venv/bin/python -m tests.check_pr_proof --manifest verification-report/manifest.json
open verification-report/index.html
```

The terminal scenario also needs `pip install pyte python-bidi` in the virtual environment. This runs end-to-end Playwright checks across terminal onboarding, the desktop onboarding wizard, mobile offline bundle, generated Hebrew EPUB rendering, and Chrome extension consent flow, writing `verification-report/index.html` (interactive gallery), `verification-report/summary.md` (PR Markdown summary), `verification-report/screenshots/*.png`, and `verification-report/gifs/*.gif` (requires `ffmpeg`; pass `--no-gif` to skip GIF encoding, `--scenarios ...` to run specific flows, or `--publish-assets` to push commit-scoped images/GIFs to the orphan `pr-verification-assets` branch and rewrite `summary.md` with ready-to-embed GitHub URLs).

## Contributing

Contributions are welcome through pull requests. Fork the repository, create a branch in your fork and open a pull request against `main`. Direct pushes to `main` are blocked, and only the repository owner, [@aviadch](https://github.com/aviadch), can approve and merge.

Follow the [pull request rules](AGENTS.md), including the verification proof. From a fork, run the suite without `--publish-assets` and drag the screenshots or GIFs into the pull request description.

## License

[MIT](LICENSE). The license covers E-Ton's code, not articles from publishers. Their own terms apply.
