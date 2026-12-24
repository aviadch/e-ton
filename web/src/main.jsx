import React, { useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  ChevronLeft,
  CircleHelp,
  Clock3,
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

function App() {
  const [step, setStep] = useState(0)
  const [form, setForm] = useState(initial)
  const [saved, setSaved] = useState(false)
  const help = useRef(null)
  const heading = useRef(null)
  const update = (patch) => {
    setForm((prev) => ({ ...prev, ...patch }))
    setSaved(false)
  }
  function go(n) {
    setStep(n)
    requestAnimationFrame(() => {
      heading.current?.focus({ preventScroll: true })
      window.scrollTo(0, 0)
    })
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
                בוחרים מקורות חדשות מישראל, קובעים שעה ומקבלים מהדורה אחת בעברית, עם הכתבות המקוריות
                לקריאה נוחה בקינדל.
              </p>
              <div className="start">
                <button className="primary" onClick={() => go(1)}>
                  להכנת העיתון שלי
                  <ArrowLeft />
                </button>
                {__HAS_SAMPLE__ && (
                  <a href="./sample.epub" download="E-Ton.epub">
                    <BookOpen size={19} />
                    הורדת דוגמה
                  </a>
                )}
              </div>
              <p className="small">
                <LockKeyhole size={15} />
                ללא הרשמה · ההגדרות נשארות במחשב שלך
              </p>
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
                            פתחו את קובץ ה־DMG וגררו את E-Ton לתיקיית Applications. גרסת פיתוח
                            למחשבי Apple Silicon, ללא אישור הפצה של Apple.
                          </p>
                          <a download href="./E-Ton.dmg">
                            <Download size={18} />
                            הורדת היישום ל־Mac
                          </a>
                        </>
                      ) : (
                        <p className="hint">קובץ ההתקנה אינו זמין בגרסה זו של האתר.</p>
                      )}
                    </li>
                    <li>
                      <strong>פותחים את E-Ton מתוך Applications</strong>
                      <p className="hint">
                        בהפעלה הראשונה בוחרים את <bdi>E-Ton.settings.json</bdi>, מאשרים את ההגדרות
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
          בוחרים מה לקרוא ומורידים קובץ הגדרות אישי. האתר פועל בדפדפן, בלי חשבון ובלי לשלוח את
          הבחירות לשרת. רענון הדף מאפס את הטופס.
        </p>
        <p>
          היישום ב־Mac קורא את הקובץ ומכין מהדורות מאתרי החדשות שבחרת. הזמינות תלויה בכל אתר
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
