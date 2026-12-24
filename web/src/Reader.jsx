import React from "react"
import { BatteryFull, Wifi } from "lucide-react"

const towers = [
  [4, 79, 17],
  [23, 54, 25],
  [51, 64, 12],
  [65, 21, 22],
  [89, 35, 19],
  [110, 77, 12],
  [124, 50, 23],
  [150, 72, 15],
  [168, 91, 28],
  [199, 80, 11],
  [213, 101, 20],
  [236, 97, 18],
  [257, 105, 11],
  [271, 111, 17],
]

function Coast() {
  return (
    <svg viewBox="0 0 420 190" className="coast" role="img" aria-label="איור של חוף תל אביב">
      <defs>
        <pattern id="shade" width="3" height="3" patternUnits="userSpaceOnUse">
          <path stroke="currentColor" strokeWidth=".85" d="M0 3 3 0" />
        </pattern>
        <pattern id="windows" width="5" height="6" patternUnits="userSpaceOnUse">
          <path stroke="currentColor" strokeWidth="2" d="M1 2h3" />
        </pattern>
        <pattern id="water" width="44" height="9" patternUnits="userSpaceOnUse">
          <path stroke="currentColor" strokeWidth="1" d="M3 1h24M22 6h16M6 5h5" />
        </pattern>
        <g id="palm" fill="currentColor">
          <path d="M0 0Q11-30 4-67Q7-68 8-65Q15-38 7 0Z" />
          {[-88, -58, -30, 0, 30, 58, 88].map((a) => (
            <path
              key={a}
              transform={`translate(6 -65) rotate(${a})`}
              d="M0 2Q3-24 31-20Q17-17 12-9L11-15 9-7 8-11Z"
            />
          ))}
        </g>
      </defs>
      <circle cx="303" cy="70" r="40" fill="url(#shade)" />
      <path
        d="M232 66H381M249 76H348M274 85H392M208 85H257M0 49H60M90 57H202M11 71H177"
        stroke="currentColor"
        opacity=".45"
      />
      <g fill="#eaeae4" stroke="currentColor" strokeWidth="1.6">
        {towers.map(([x, y, w], i) => (
          <g key={x}>
            <rect x={x} y={y} width={w} height={130 - y} />
            <path d={`M${x + w} ${y}l6 4V130h-6Z`} fill="currentColor" />
            <rect
              x={x + 2}
              y={y + 3}
              width={w - 4}
              height={125 - y}
              fill={i % 2 ? "url(#windows)" : "url(#shade)"}
              stroke="none"
            />
            {i % 3 === 0 && <path d={`M${x + 3} ${y}v-5h6v5m-3-5v-9`} />}
          </g>
        ))}
      </g>
      <path fill="currentColor" d="M0 116q58-14 110 1t180 8l34 5H0Z" />
      <path fill="url(#water)" stroke="currentColor" d="M0 130H425V195H0Z" />
      <path fill="#eaeae4" d="M0 134H218Q46 143 193 190H0Z" />
      <path fill="url(#shade)" d="M0 134H165Q-4 149 147 190H0Z" />
      <path
        fill="currentColor"
        d="M0 140Q42 137 96 190H0ZM322 149h60l-8 6h-45ZM350 104v42h-27ZM354 111l20 35h-20Z"
      />
      <use href="#palm" transform="translate(31 165) scale(1.65)" />
      <use href="#palm" transform="translate(62 173) rotate(10) scale(1.15)" />
      <use href="#palm" transform="translate(6 163) rotate(-17) scale(.95)" />
      <path
        stroke="currentColor"
        strokeWidth="2.4"
        fill="none"
        d="M184 36q11-5 17 5 4-13 15-13M213 52q8-3 13 3 4-8 12-8M355 22q9-4 14 3 3-9 12-10"
      />
    </svg>
  )
}

export default function Reader({ date, form, welcome }) {
  return (
    <aside className="preview" aria-label="המחשה של העיתון בקינדל">
      <div className="halo" />
      <div className="reader">
        <div className="screen">
          <div className="status">
            <BatteryFull size={15} />
            <Wifi size={11} />
            <span>{form.time}</span>
          </div>
          <div className="nameplate">עיתון</div>
          <div className="dateline">
            <span>{date}</span>
            <strong>מהדורה לדוגמה</strong>
          </div>
          <Coast />
          <h3>{welcome ? "מן הארכיון" : `עד ${form.max_articles} כתבות במהדורה`}</h3>
          {welcome ? (
            <div className="archive">
              <b>הכרזה על הקמת מדינת ישראל</b>
              <p>
                בארץ־ישראל קם העם היהודי, בה עוצבה דמותו הרוחנית, הדתית והמדינית, בה חי חיי קוממיות
                ממלכתית, בה יצר נכסי תרבות לאומיים וכלל־אנושיים והוריש לעולם כולו את ספר הספרים
                הנצחי.
              </p>
            </div>
          ) : (
            <div className="paper-list">
              {form.publishers.map((name) => (
                <bdi key={name}>{name}</bdi>
              ))}
            </div>
          )}
        </div>
        <span className="kindle">kindle</span>
      </div>
    </aside>
  )
}
