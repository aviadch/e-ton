import React, { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Bot,
  Check,
  ChevronDown,
  ChevronLeft,
  CircleHelp,
  Clock3,
  Copy,
  Download,
  ExternalLink,
  FileDown,
  Laptop,
  LockKeyhole,
  Mail,
  Minus,
  Newspaper,
  Plus,
  Sunrise,
  Terminal,
  Type,
  X,
} from "lucide-react"
import "@fontsource-variable/frank-ruhl-libre"
import "@fontsource-variable/heebo"
import "./style.css"
import preset from "../../examples/israel.json"
import { topics, days } from "../../examples/onboarding.json"
import Reader from "./Reader"

const date = new Intl.DateTimeFormat("he-IL", {
  dateStyle: "full",
  timeZone: "Asia/Jerusalem",
}).format(new Date())
const publishers = preset.publishers.map((p) => p.name)
const initial = {
  publishers,
  interests: preset.interests,
  max_articles: preset.max_articles,
  recurring: false,
  days: days.slice(0, 5),
  time: "07:00",
  mode: "local",
  sender: "",
  kindle: "",
}
const providers = [
  [
    "Gmail",
    ["gmail.com", "googlemail.com"],
    "https://myaccount.google.com/apppasswords",
    "הפעילו אימות דו־שלבי וצרו סיסמת יישום בשם E-Ton.",
  ],
  [
    "iCloud",
    ["icloud.com", "mac.com", "me.com"],
    "https://account.apple.com",
    "בתפריט הכניסה והאבטחה בחרו בסיסמאות ייעודיות ליישומים.",
  ],
  [
    "Fastmail",
    ["fastmail.com", "fastmail.fm"],
    "https://app.fastmail.com/settings/security/apps",
    "צרו סיסמת יישום עם הרשאת SMTP.",
  ],
  [
    "Outlook",
    ["outlook.com", "hotmail.com", "live.com"],
    "https://account.live.com/proofs/manage/additional",
    "חלק מחשבונות Microsoft חוסמים כניסה בסיסמת יישום. בדקו אם היא זמינה בחשבון.",
  ],
]
const modes = [
  ["local", Laptop, "שמירה במחשב"],
  ["manual", BookOpen, "העלאה ידנית לקינדל"],
  ["email", Mail, "שליחה לקינדל בדוא״ל"],
]
const labels = ["תוכן", "תזמון", "קבלה", "התקנה"]
const dayLabels = ["א׳", "ב׳", "ג׳", "ד׳", "ה׳", "ו׳", "ש׳"]
const email = /^[a-z0-9_+%-]+(?:\.[a-z0-9_+%-]+)*@[a-z0-9.-]+$/i
const ROOT = import.meta.env.BASE_URL
const OFFLINE = import.meta.env.MODE === "offline"
const HOME_URL = OFFLINE ? "#" : ROOT
const SETTINGS_URL = OFFLINE ? "#settings" : `${ROOT}settings`
const onSettingsPage = () =>
  OFFLINE
    ? location.hash === SETTINGS_URL
    : /^\/settings(\.html)?\/?$/.test(location.pathname)
const HEBREW_FONT_GUIDE_URL = "https://noamlerner.com/he/posts/kindle_hebrew_font/"
const GOOGLE_FONTS_HEBREW_URL = "https://fonts.google.com/?subset=hebrew"
const INSTALL_COMMAND = "curl -fsSL https://e-ton.netlify.app/install.sh | bash"
const GPT_FONT_PROMPT = `עזור לי להתקין פונטים תומכי עברית על מכשיר ה-Kindle שלי באמצעות Computer Use.

פעל לפי השלבים הבאים ועצור לאישור ממני לפני פעולות בלתי צפויות:
1. ודא שה-Kindle מחובר למחשב בכבל USB ולא נעול. בדוק ב-Finder (ב-Mac) או בסייר הקבצים (ב-Windows) אם הכונן Kindle מופיע.
   - אם מדובר בדגם חדש (2024+) ב-Mac שמשתמש ב-MTP ולא מופיע ככונן רגיל ב-Finder, בדוק אם מותקן Send to Kindle (USB File Manager) או OpenMTP, או עדכן אותי מה להתקין כדי לגשת לקבצי המכשיר.
2. פתח בדפדפן את https://fonts.google.com/?subset=hebrew והורד פונט עברי חינמי מומלץ לקריאה (למשל Frank Ruhl Libre או Open Sans — שאל אותי אם יש לי העדפה, ואם לא, בחר ב-Frank Ruhl Libre). לחץ על Get font ואז Download all להורדת קובץ ה-ZIP.
3. חלץ את קובץ ה-ZIP בתיקיית ההורדות ומצא את קבצי הפונט בסיומת .ttf (עדיף קבצי Regular/Bold מתוך תיקיית static אם קיימת, ואם לא — את קובצי ה-Variable .ttf).
4. פתח את התיקייה הראשית של ה-Kindle, אתר את התיקייה fonts (באותיות קטנות בלבד; אם אינה קיימת, צור אותה בתיקייה הראשית), והעתק את קבצי ה-.ttf ישירות לתוך Kindle/fonts (ללא תיקיות משנה).
5. נתק את ה-Kindle מהמחשב בצורה בטוחה (Eject), והסבר לי איך לבחור את הפונט במכשיר: פתיחת ספר בעברית -> לחיצה בחלק העליון של המסך -> Aa -> Font -> Font Family -> בחירת הפונט החדש.`

async function copyText(text) {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {}
  }
  const area = document.createElement("textarea")
  area.value = text
  area.style.position = "fixed"
  area.style.opacity = "0"
  document.body.appendChild(area)
  area.select()
  let ok = false
  try {
    ok = document.execCommand("copy")
  } catch {}
  area.remove()
  return ok
}

function download(form) {
  const { publishers, interests, max_articles, recurring, time, days, mode, sender, kindle } = form
  const data = {
    version: 1,
    publishers,
    interests,
    max_articles,
    schedule: recurring ? { time, days } : null,
    delivery: mode === "email" ? { mode, sender, kindle } : { mode },
  }
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  )
  const link = document.createElement("a")
  link.download = "E-Ton.settings.json"
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

function External({ href, children }) {
  return (
    <a target="_blank" rel="noreferrer" href={href}>
      {children}
      <ExternalLink size={14} />
    </a>
  )
}

function Command({ className = "" }) {
  // Wrap only between words, so the address never breaks at its hyphen.
  return (
    <pre className={`command ${className}`} dir="ltr">
      {INSTALL_COMMAND.split(" ").map((word, i) => (
        <React.Fragment key={i}>
          {i > 0 && " "}
          <span>{word}</span>
        </React.Fragment>
      ))}
    </pre>
  )
}

function InstallCommand({ copied, onCopy, children }) {
  return (
    <>
      <Command className="prompt-box" />
      <div className="prompt-actions">
        <button type="button" className="prompt-btn" onClick={onCopy}>
          {copied ? <Check size={16} /> : <Terminal size={16} />}
          {copied ? "הפקודה הועתקה" : "העתקת פקודת ההתקנה"}
        </button>
        {children}
      </div>
      <p className="hint install-note">
        ייתכן שה־Mac יזהיר לפני הדבקת פקודה מאתר. ודאו שהיא זהה לפקודה שכאן ובחרו ״הדבקה בכל זאת״.
        אפשר לקרוא קודם את <a href={`${ROOT}install.sh`}>קוד ההתקנה</a>.
      </p>
    </>
  )
}

function App() {
  const [step, setStep] = useState(() => (onSettingsPage() ? 1 : 0))
  const [form, setForm] = useState(initial)
  const [saved, setSaved] = useState(false)
  const [hebrewFonts, setHebrewFonts] = useState(null)
  const [showFontPrompt, setShowFontPrompt] = useState(false)
  const [copiedPrompt, setCopiedPrompt] = useState(false)
  const [copiedCommand, setCopiedCommand] = useState(false)
  const [showDmg, setShowDmg] = useState(false)
  const copyTimer = useRef(null)
  const help = useRef(null)
  const heading = useRef(null)
  async function handleCopyPrompt() {
    await copyText(GPT_FONT_PROMPT)
    setCopiedPrompt(true)
    clearTimeout(copyTimer.current)
    copyTimer.current = setTimeout(() => setCopiedPrompt(false), 2500)
  }
  async function handleCopyCommand() {
    if (!(await copyText(INSTALL_COMMAND))) return
    setCopiedCommand(true)
    setTimeout(() => setCopiedCommand(false), 2500)
  }
  const update = (patch) => {
    setForm((prev) => ({ ...prev, ...patch }))
    setSaved(false)
  }
  useEffect(() => {
    const sync = () => go(onSettingsPage() ? 1 : 0)
    window.addEventListener("popstate", sync)
    return () => window.removeEventListener("popstate", sync)
  }, [])
  useEffect(() => {
    document.title = step ? "הגדרות · עיתון" : "עיתון · העיתון האישי שלך לקינדל"
  }, [step])
  function go(n) {
    // Moving between the pages without a reload keeps the answers in the form.
    if (n > 0 !== onSettingsPage()) history.pushState(null, "", n ? SETTINGS_URL : HOME_URL)
    setStep(n)
    requestAnimationFrame(() => {
      heading.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    })
  }
  function openSettings(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    help.current.close()
    go(1)
  }
  function choices(key, options, names = options) {
    return options.map((v, i) => {
      const on = form[key].includes(v)
      return (
        <button
          key={v}
          aria-pressed={on}
          onClick={() =>
            update({ [key]: options.filter((x) => (x === v ? !on : form[key].includes(x))) })
          }
        >
          {key === "publishers" && <i>{on && <Check size={14} />}</i>}
          <bdi>{names[i]}</bdi>
        </button>
      )
    })
  }
  const provider = providers.find((p) => p[1].includes(form.sender.split("@")[1]?.toLowerCase()))
  const validSender = provider && email.test(form.sender)
  const validKindle = email.test(form.kindle) && form.kindle.toLowerCase().endsWith("@kindle.com")
  const disabled =
    (step === 1 && !form.publishers.length) ||
    (step === 2 && form.recurring && (!form.days.length || !form.time)) ||
    (step === 3 && form.mode === "email" && !(validSender && validKindle))
  return (
    <>
      <header>
        <button className="brand" onClick={() => go(0)} aria-label="עיתון, דף הבית">
          <Newspaper size={30} strokeWidth={1.75} />
          עיתון
        </button>
        <span className="today">{date}</span>
        <a className="docs" href="https://github.com/aviadch/e-ton" target="_blank" rel="noreferrer">
          GitHub
        </a>
        <button className="help" onClick={() => help.current.showModal()}>
          <CircleHelp size={18} />
          איך זה עובד?
        </button>
      </header>
      <main className={step ? "wizard" : "welcome"}>
        <section>
          {step === 0 ? (
            <>
              <div className="eyebrow">
                <Sunrise size={22} />
                מהדורה אישית לקינדל
              </div>
              <h1 ref={heading} tabIndex="-1">
                העיתון שלך,
                <br />
                <em>בכל בוקר.</em>
              </h1>
              <p className="intro">
                כתבות מקוריות מאתרי החדשות בישראל, במהדורה אחת בעברית לקריאה נוחה בקינדל.
              </p>
              {__HAS_INSTALLER__ ? (
                <div className="get">
                  <h2>התקנה ב־Mac</h2>
                  <div className="get-command" dir="ltr">
                    <Command />
                    <button className="primary" onClick={handleCopyCommand} dir="rtl">
                      {copiedCommand ? <Check size={18} /> : <Copy size={18} />}
                      <span aria-live="polite">{copiedCommand ? "הועתק" : "העתקה"}</span>
                    </button>
                  </div>
                  <p>
                    מדביקים ב־<bdi>Terminal</bdi>, עונים על כמה שאלות והמהדורה הראשונה בדרך.
                  </p>
                  <p className="small">
                    למחשבי Apple Silicon · ללא הרשמה ·{" "}
                    <a href={`${ROOT}install.sh`}>קוד ההתקנה</a>
                    <br />
                    ה־Mac מזהיר לפני ההדבקה? ודאו שהפקודה זהה ובחרו ״הדבקה בכל זאת״.
                  </p>
                </div>
              ) : null}
              <div className="start">
                <a
                  className={__HAS_INSTALLER__ ? undefined : "primary"}
                  href={SETTINGS_URL}
                  onClick={openSettings}
                >
                  הגדרה באתר, בלי Terminal
                  <ArrowLeft size={18} />
                </a>
                {__HAS_SAMPLE__ && (
                  <a href={`${ROOT}sample.epub`} download="E-Ton.epub">
                    <BookOpen size={18} />
                    הורדת דוגמה
                  </a>
                )}
              </div>
            </>
          ) : (
            <>
              <nav aria-label="שלבי ההגדרה">
                {labels.map((name, i) => (
                  <button
                    key={name}
                    disabled={i + 1 >= step}
                    aria-current={i + 1 === step ? "step" : undefined}
                    onClick={() => go(i + 1)}
                  >
                    <span>{i + 1 < step ? <Check size={15} /> : i + 1}</span>
                    {name}
                  </button>
                ))}
              </nav>
              <h1 ref={heading} tabIndex="-1">
                {
                  [
                    "",
                    "מה נקרא היום?",
                    "מתי להכין את העיתון?",
                    "איך לקבל את העיתון?",
                    "עוברים למחשב",
                  ][step]
                }
              </h1>
              {step === 1 && (
                <>
                  <h2>מקורות חדשות</h2>
                  <div className="publishers">{choices("publishers", publishers)}</div>
                  {!form.publishers.length && <small role="alert">יש לבחור לפחות מקור אחד.</small>}
                  <div className="quantity">
                    <h2>מספר כתבות מרבי</h2>
                    <button
                      aria-label="הפחתה"
                      disabled={form.max_articles <= 1}
                      onClick={() => update({ max_articles: form.max_articles - 1 })}
                    >
                      <Minus size={17} />
                    </button>
                    <output>{form.max_articles}</output>
                    <button
                      aria-label="הוספה"
                      disabled={form.max_articles >= 100}
                      onClick={() => update({ max_articles: form.max_articles + 1 })}
                    >
                      <Plus size={17} />
                    </button>
                  </div>
                  <h2>תחומי עניין לסוכן אישי</h2>
                  <p className="hint">
                    לבחירת כתבות בעזרת סוכן AI בלבד. בתזמון רגיל הכתבות נבחרות לפי הסדר באתרי
                    החדשות.
                  </p>
                  <div className="chips">{choices("interests", topics)}</div>
                </>
              )}
              {step === 2 && (
                <>
                  <div className="options">
                    <button
                      aria-pressed={!form.recurring}
                      onClick={() => update({ recurring: false })}
                    >
                      <Newspaper />
                      לפי בקשה
                    </button>
                    <button
                      aria-pressed={form.recurring}
                      onClick={() => update({ recurring: true })}
                    >
                      <Clock3 />
                      בימים קבועים
                    </button>
                  </div>
                  {form.recurring ? (
                    <>
                      <h2>ימי השבוע</h2>
                      <div className="days">{choices("days", days, dayLabels)}</div>
                      {!form.days.length && <small role="alert">יש לבחור לפחות יום אחד.</small>}
                      <label>
                        שעת ההכנה
                        <input
                          type="time"
                          required
                          value={form.time}
                          onChange={(e) => update({ time: e.target.value })}
                        />
                      </label>
                      <p className="hint">
                        לפי שעון ה־Mac. אם המחשב במצב שינה, ההכנה תתחיל אחרי שיתעורר. נדרש חיבור
                        לאינטרנט.
                      </p>
                    </>
                  ) : (
                    <p>
                      כשרוצים לקרוא, פותחים את היישום ב־Mac ובוחרים בהכנת מהדורה. אפשר להכין מהדורה
                      אחת ביום.
                    </p>
                  )}
                </>
              )}
              {step === 3 && (
                <>
                  <div className="options">
                    {modes.map(([mode, Icon, title]) => (
                      <button
                        key={mode}
                        aria-pressed={form.mode === mode}
                        onClick={() => update({ mode })}
                      >
                        <Icon />
                        {title}
                      </button>
                    ))}
                  </div>
                  {form.mode === "local" && (
                    <p>כל מהדורה תישמר במחשב כקובץ EPUB לקריאה גם ללא חיבור לרשת.</p>
                  )}
                  {form.mode === "manual" && (
                    <p>
                      המהדורה תישמר במחשב. אפשר להעלות את הקובץ דרך{" "}
                      <External href="https://www.amazon.com/sendtokindle">Send to Kindle</External>{" "}
                      כשנוח לך.
                    </p>
                  )}
                  {form.mode === "email" && (
                    <>
                      <div className="addresses">
                        {["sender", "kindle"].map((key, i) => (
                          <label key={key}>
                            {i ? "כתובת הקינדל" : "כתובת השולח"}
                            <input
                              type="email"
                              maxLength="254"
                              autoComplete="off"
                              dir="ltr"
                              placeholder={i ? "reader@kindle.com" : "you@gmail.com"}
                              value={form[key]}
                              onChange={(e) => update({ [key]: e.target.value.trim() })}
                            />
                          </label>
                        ))}
                      </div>
                      <p className="hint">נתמכים Gmail, iCloud, Fastmail ו־Outlook.</p>
                      {form.sender && !validSender && (
                        <small role="alert">יש להזין כתובת תקינה מספק נתמך.</small>
                      )}
                      {form.kindle && !validKindle && (
                        <small role="alert">
                          כתובת הקינדל צריכה להסתיים ב־<bdi>@kindle.com</bdi>.
                        </small>
                      )}
                      <ol>
                        <li>
                          פתחו את{" "}
                          <External href="https://www.amazon.com/mycd">הגדרות Amazon</External>. תחת
                          Preferences ← Personal Document Settings העתיקו את כתובת הקינדל והוסיפו את
                          השולח לרשימת הכתובות המאושרות.
                        </li>
                        <li>
                          {provider ? (
                            <>
                              <External href={provider[2]}>הגדרות {provider[0]}</External> ·{" "}
                              {provider[3]}
                            </>
                          ) : (
                            "לאחר הזנת כתובת השולח יופיע קישור ליצירת סיסמת יישום."
                          )}{" "}
                          את הסיסמה מזינים רק ביישום במחשב.
                        </li>
                      </ol>
                      <p className="hint">
                        {form.recurring
                          ? "היישום יבקש אישור לשליחה אוטומטית בימים שבחרת."
                          : "היישום יבקש אישור לפני שליחת המהדורה."}
                      </p>
                    </>
                  )}
                  <div className="fonts-check">
                    <h2 className="fonts-title">
                      <Type size={18} />
                      האם בקינדל שלך יש פונטים תומכי עברית?
                    </h2>
                    <p className="hint">
                      בחלק מדגמי הקינדל (בעיקר ישנים יותר) עברית דורשת התקנת פונט עברי, וגם בדגמים
                      חדשים הוספת פונט משפרת משמעותית את חוויית הקריאה.
                    </p>
                    <div className="font-choice">
                      <button
                        type="button"
                        aria-pressed={hebrewFonts === true}
                        onClick={() => setHebrewFonts(true)}
                      >
                        כן, יש לי
                      </button>
                      <button
                        type="button"
                        aria-pressed={hebrewFonts === false}
                        onClick={() => setHebrewFonts(false)}
                      >
                        לא, צריך להוסיף
                      </button>
                    </div>
                    {hebrewFonts === true && (
                      <p className="hint">מצוין! המהדורה תיבנה בעברית עם כיוון קריאה מימין לשמאל.</p>
                    )}
                    {hebrewFonts === false && (
                      <div className="fonts-submenu" role="region" aria-label="הוספת פונטים בעברית לקינדל">
                        <div className="fonts-card">
                          <div className="fonts-card-title">
                            <BookOpen size={17} />
                            מדריך הוספה ידנית לקינדל
                          </div>
                          <p className="hint">
                            מורידים פונט עברי חינמי מ־Google Fonts (כמו Open Sans או Frank Ruhl
                            Libre), מחברים את הקינדל למחשב ב־USB, מעתיקים את קבצי ה־TTF לתיקיית{" "}
                            <bdi>fonts</bdi> ובוחרים אותו בקינדל תחת <bdi>Aa ← Font</bdi>.
                          </p>
                          <div className="fonts-links">
                            <External href={HEBREW_FONT_GUIDE_URL}>
                              למדריך המלא להוספת פונטים בעברית
                            </External>
                            <External href={GOOGLE_FONTS_HEBREW_URL}>Google Fonts בעברית</External>
                          </div>
                        </div>
                        <div className="fonts-card">
                          <div className="fonts-card-title">
                            <Bot size={17} />
                            ביצוע אוטומטי בעזרת GPT (Computer Use)
                          </div>
                          <p className="hint">
                            חברו את הקינדל למחשב בכבל USB, העתיקו את ההנחיות והדביקו ב־ChatGPT עם
                            Computer Use כדי שיתקין עבורכם את הפונט העברי בקינדל.
                          </p>
                          <div className="prompt-actions">
                            <button
                              type="button"
                              className="prompt-btn"
                              onClick={handleCopyPrompt}
                            >
                              {copiedPrompt ? <Check size={16} /> : <Copy size={16} />}
                              {copiedPrompt ? "הפרומפט הועתק" : "העתקת הפרומפט ל־GPT"}
                            </button>
                            <button
                              type="button"
                              className="prompt-toggle"
                              aria-expanded={showFontPrompt}
                              onClick={() => setShowFontPrompt((v) => !v)}
                            >
                              {showFontPrompt ? "הסתרת הפרומפט" : "הצגת הפרומפט"}
                              <ChevronDown size={16} />
                            </button>
                          </div>
                          {showFontPrompt && <pre className="prompt-box">{GPT_FONT_PROMPT}</pre>}
                        </div>
                      </div>
                    )}
                  </div>
                </>
              )}
              {step === 4 && (
                <>
                  <p>
                    {form.publishers.length} מקורות · עד {form.max_articles} כתבות ·{" "}
                    {modes.find((m) => m[0] === form.mode)[2]}
                    <br />
                    {form.recurring
                      ? "בימים " +
                        form.days.map((d) => dayLabels[days.indexOf(d)]).join(" ") +
                        " בשעה " +
                        form.time
                      : "לפי בקשה"}
                  </p>
                  <ol className="install">
                    <li>
                      <strong>שומרים את הבחירות</strong>
                      <p className="hint">
                        הקובץ אישי{form.mode === "email" ? " וכולל את כתובות הדוא״ל שלך" : ""}. אין
                        בו סיסמאות.
                      </p>
                      <button
                        className="primary"
                        onClick={() => {
                          download(form)
                          setSaved(true)
                        }}
                      >
                        <FileDown size={19} />
                        {saved ? "הורדה חוזרת של ההגדרות" : "הורדת קובץ ההגדרות"}
                      </button>
                    </li>
                    <li>
                      <strong>מתקינים את עיתון ב־Mac</strong>
                      {__HAS_INSTALLER__ ? (
                        <>
                          <p className="hint">
                            פתחו את <bdi>Terminal</bdi> (מסוף) דרך חיפוש Spotlight, הדביקו את הפקודה
                            ולחצו Enter. היא מורידה את עיתון, מעתיקה אותו לתיקיית היישומים ופותחת
                            את ההגדרה. למחשבי Apple Silicon.
                          </p>
                          <InstallCommand copied={copiedCommand} onCopy={handleCopyCommand}>
                            <button
                              type="button"
                              className="prompt-toggle"
                              aria-expanded={showDmg}
                              onClick={() => setShowDmg((v) => !v)}
                            >
                              התקנה בלי Terminal
                              <ChevronDown size={16} />
                            </button>
                          </InstallCommand>
                          {showDmg && (
                            <div className="fonts-card" role="region" aria-label="התקנה בלי Terminal">
                              <p className="hint">
                                עיתון עדיין לא אושר על ידי Apple, ולכן ה־Mac יחסום את הפתיחה הראשונה.
                                אשרו אותה פעם אחת, רק אם הורדתם את הקובץ מהאתר הזה:
                              </p>
                              <ol className="hint">
                                <li>
                                  פתחו את קובץ ה־DMG וגררו את E-Ton לתיקיית <bdi>Applications</bdi>.
                                </li>
                                <li>פתחו את E-Ton וסגרו את הודעת החסימה.</li>
                                <li>
                                  בהגדרות המערכת, תחת ״פרטיות ואבטחה״, גללו למטה ולחצו ״פתח בכל זאת״.
                                </li>
                              </ol>
                              <a download href={`${ROOT}E-Ton.dmg`}>
                                <Download size={18} />
                                הורדת היישום ל־Mac
                              </a>
                            </div>
                          )}
                        </>
                      ) : (
                        <p className="hint">קובץ ההתקנה אינו זמין בגרסה זו של האתר.</p>
                      )}
                    </li>
                    <li>
                      <strong>בוחרים את קובץ ההגדרות ב־E-Ton</strong>
                      <p className="hint">
                        ב־Terminal בוחרים ״קובץ הגדרות מהאתר״ וגוררים לחלון את{" "}
                        <bdi>E-Ton.settings.json</bdi>. ביישום בוחרים את הקובץ בהפעלה הראשונה. מאשרים
                        ומכינים מהדורה ראשונה. פרופיל קיים יישמר.
                      </p>
                    </li>
                  </ol>
                </>
              )}
              <div className="actions">
                <button onClick={() => go(step - 1)}>
                  <ArrowRight size={18} />
                  חזרה
                </button>
                {step < 4 && (
                  <button disabled={disabled} className="primary" onClick={() => go(step + 1)}>
                    המשך
                    <ChevronLeft size={20} />
                  </button>
                )}
              </div>
            </>
          )}
        </section>
        <Reader date={date} form={form} welcome={!step} />
      </main>
      <footer>
        <span>עיתון · E-Ton</span>
        <span>גרסת פיתוח ל־Mac עם Apple Silicon</span>
      </footer>
      <dialog ref={help} aria-labelledby="help-title">
        <button aria-label="סגירה" onClick={() => help.current.close()}>
          <X />
        </button>
        <h2 id="help-title">איך זה עובד?</h2>
        <p>
          מריצים פקודה אחת ב־Terminal. היא מתקינה את עיתון, שואלת מה לקרוא ומתי ומציעה להכין מהדורה
          ראשונה. שום דבר לא נשמר לפני אישור בסוף.
        </p>
        <p>
          אפשר גם לבחור{" "}
          <a href={SETTINGS_URL} onClick={openSettings}>
            בעמוד ההגדרות
          </a>{" "}
          ולהוריד קובץ הגדרות אישי. האתר פועל בדפדפן, בלי חשבון ובלי לשלוח את
          הבחירות לשרת. רענון הדף מאפס את הטופס.
        </p>
        <p>
          היישום ב־Mac מכין מהדורות מאתרי החדשות שבחרת. הזמינות תלויה בכל אתר
          ובהרשאות הקריאה. כתבות חסומות עשויות להישמט.
        </p>
        <p>
          אפשר לשמור את העיתון במחשב או להעביר אותו לקינדל דרך Amazon. לשליחה במייל נדרשת סיסמת
          יישום שנשמרת בצרור המפתחות של ה־Mac.
        </p>
      </dialog>
    </>
  )
}
createRoot(document.getElementById("root")).render(<App />)
