const months = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ")
const monthDate = /\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? +(\d{1,2})(?:st|nd|rd|th)?\b(?:,? +(\d{4})\b)?/g
const pad = n => String(n).padStart(2, "0")
const weekdays = "mon tue wed thu fri sat sun".split(" ")
const relative = { today: 0, 今天: 0, tomorrow: 1, 明天: 1, 后天: 2, 大后天: 3 }
const weekday = /\b(?:(next|this) )?(mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b|(下|本|这)?(?:周|星期)([一二三四五六日天])/g

function calendarDate(text, firstDay) {
  const first = new Date(firstDay + "T00:00:00Z")
  if (!Number.isFinite(+first) || !first.toISOString().startsWith(firstDay)) return null
  const shift = days => new Date(+first + days * 86400000).toISOString().slice(0, 10) + " "
  function byWeekday(_, week, english, cnWeek, chinese) {
    const today = (first.getUTCDay() + 6) % 7
    const target = english ? weekdays.indexOf(english.slice(0, 3)) : "一二三四五六日".indexOf(chinese.replace("天", "日"))
    const distance = target - today
    if (week === "next" || cnWeek === "下") return shift(distance + 7)
    return shift(week || cnWeek ? distance : (distance + 7) % 7)
  }
  function absolute(year, month, day) {
    const suffix = "-" + pad(month) + "-" + pad(day)
    const currentYear = Number(firstDay.slice(0, 4))
    return (year || currentYear + Number(currentYear + suffix < firstDay)) + suffix
  }
  const normalized = text
    .replace(monthDate, (_, m, d, y) => absolute(y, months.indexOf(m.slice(0, 3)) + 1, d))
    .replace(/(?<!\d)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]/g, (_, y, m, d) => absolute(y, m, d) + " ")
    .replace(/\b(?:today|tomorrow)\b|今天|明天|大?后天/g, word => shift(relative[word]))
    .replace(weekday, byWeekday)
  const dates = normalized.match(/(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)/g)
  if (dates?.length !== 1) return null
  const date = new Date(dates[0] + "T00:00:00Z")
  if (!Number.isFinite(+date) || !date.toISOString().startsWith(dates[0])) return null
  const rest = normalized.replace(dates[0], " ")
  if (/(?:[-–—~至]|\b(?:to|through|until|or)\b)\s*\d|[一二两三四五六七八九十\d](?:到|至|[-–—~])/.test(rest)) return null
  const time = clock(rest)
  return time ? dates[0] + "T" + time : null
}

function numeral(value) {
  if (!value || value === "半") return value ? 30 : 0
  if (/^\d+$/.test(value)) return Number(value)
  const digits = "零一二三四五六七八九"
  const [tens, units] = value.replace("两", "二").split("十")
  if (units === undefined) return tens.length === 1 ? digits.indexOf(tens) : NaN
  if (tens.length > 1 || units.length > 1 || value.includes("十十")) return NaN
  return 10 * digits.indexOf(tens || "一") + digits.indexOf(units)
}

function clock(text) {
  text = text.replace(/([点时])([一三])刻/g, (_, unit, q) => unit + (q === "一" ? "15" : "45") + "分")
    .replace(/([点时])零([一二三四五六七八九])/g, "$1$2")
  text = text.replace(/([ap])\.m\.?/g, "$1m").replace(/\bnoon\b/g, "12:00").replace(/\bmidnight\b/g, "00:00")
  const chinese = /(?<!\d)(?:(凌晨|早上|上午|中午|下午|傍晚|晚上)\s*)?(\d{1,2}|[一二两三四五六七八九十]{1,3})(?:[点时](半|[\d零一二三四五六七八九十]{1,3}分?)?|:(\d\d))/g
  let invalid = false
  text = text.replace(chinese, (whole, period, h, m, colon) => {
    if (!period && colon) return whole
    let hour = numeral(h)
    const minute = numeral(colon || m?.replace("分", ""))
    if (!Number.isFinite(hour + minute) || minute >= 60) invalid = true
    if (period) {
      if (hour > 12 && /凌晨|早上|上午/.test(period)) invalid = true
      if (hour === 12 && period === "凌晨") hour = 0
      if ((period === "中午" && hour < 6) || (hour < 12 && /下午|傍晚|晚上/.test(period))) hour += 12
    }
    return " " + pad(hour) + ":" + pad(minute)
  })
  if (invalid) return null
  const matches = [...text.matchAll(/(?<!\d)(\d{1,2})(?::(\d{2})(?:\s*([ap]m)\b)?|\s*([ap]m)\b)(?!\d)/g)]
  if (!matches.length) {
    if (/\d:|:\d|\bat\s+\d|\b(?:morning|afternoon|evening|night)\b|凌晨|早上|上午|中午|下午|傍晚|晚上/.test(text)) return null
    return "09:00"
  }
  if (matches.length !== 1) return null
  const [, h, m = "00", ampm, suffix] = matches[0]
  let hour = Number(h)
  if (ampm || suffix) {
    if (hour < 1 || hour > 12) return null
    hour = hour % 12 + ((ampm || suffix) === "pm" ? 12 : 0)
  }
  return hour < 24 && Number(m) < 60 ? pad(hour) + ":" + m : null
}

export function inboxDate(text, firstDay) {
  const note = text.normalize("NFKC").toLowerCase()
  if (/\b(?:gmt|utc|[ecmp][sd]t)\b|\d:\d\d(?:z\b|\s*[+-]\d)|\d:\d\d:/.test(note)) return null
  return calendarDate(note, firstDay)
}
