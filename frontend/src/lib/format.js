// Formatting helpers shared by every screen.

/** What is in an unmatched folder: "Season 1 · 25 videos", or that its files don't say their season. */
export function folderLine(f, t) {
  return [
    ...f.seasons.map((s) => (s.number ? t("common.seasonN", { n: s.number }) : t("unmatched.specials"))),
    t("unmatched.videos", { n: f.files }),
    f.noSeason ? t("unmatched.noSeason", { n: f.noSeason }) : null,
    f.unread ? t("unmatched.unread", { n: f.unread }) : null,
  ].filter(Boolean).join(" · ")
}

/** [1, 2, 3, 5] → "S1–S3, S5": three or more in a row are a range. */
export function formatSeasons(numbers) {
  const runs = []
  for (const n of numbers) {
    const last = runs.at(-1)
    if (last && last.at(-1) === n - 1) last.push(n)
    else runs.push([n])
  }
  return runs.flatMap((r) => (r.length > 2 ? [`S${r[0]}–S${r.at(-1)}`] : r.map((n) => `S${n}`))).join(", ")
}

export function formatBytes(bytes, digits = 1) {
  if (bytes == null) return "—"
  const units = ["B", "KB", "MB", "GB", "TB"]
  let v = bytes
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(i === 0 ? 0 : digits)} ${units[i]}`
}

export function formatRate(bytesPerSecond) {
  if (!bytesPerSecond) return "—"
  return `${formatBytes(bytesPerSecond)}/s`
}

export function formatEta(seconds, t) {
  if (seconds == null) return "—"
  if (seconds < 60) return t("time.seconds", { n: seconds })
  const m = Math.round(seconds / 60)
  if (m < 60) return t("time.minutes", { n: m })
  return t("time.hours", { n: Math.floor(m / 60), m: m % 60 })
}

/** "5 分鐘前" / "3 天前" relative to the app clock. */
export function formatAgo(iso, now, t) {
  if (!iso) return "—"
  const diff = (now.getTime() - new Date(iso).getTime()) / 1000
  if (diff < 0) {
    const ahead = -diff
    if (ahead < 3600) return t("time.inMinutes", { n: Math.max(1, Math.round(ahead / 60)) })
    if (ahead < 86400) return t("time.inHours", { n: Math.round(ahead / 3600) })
    return t("time.inDays", { n: Math.round(ahead / 86400) })
  }
  if (diff < 45) return t("time.justNow")
  if (diff < 3600) return t("time.minutesAgo", { n: Math.round(diff / 60) })
  if (diff < 86400) return t("time.hoursAgo", { n: Math.round(diff / 3600) })
  return t("time.daysAgo", { n: Math.round(diff / 86400) })
}

/** "10月4日" (zh) or "Oct 4" (en). */
export function formatMonthDay(isoDate, language) {
  if (!isoDate) return "—"
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number)
  if (language === "en") return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })
  return `${m}月${d}日`
}

export function formatDate(isoDate, language) {
  if (!isoDate) return "—"
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number)
  if (language === "en") return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" })
  return `${y}年${m}月${d}日`
}

export function formatDateTime(iso, language) {
  if (!iso) return "—"
  const d = new Date(iso)
  const opts = { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Hong_Kong" }
  return d.toLocaleString(language === "en" ? "en-US" : "zh-TW", opts)
}

export const pad2 = (n) => String(n).padStart(2, "0")
export const episodeCode = (season, episode) => `S${pad2(season)}E${pad2(episode)}`

/**
 * Weekday + time for a late-night slot.
 * same_night: Saturday 24:30 stays Saturday; next_day: becomes Sunday 00:30.
 */
export function airSlot(weekday, time, lateNight) {
  if (!time) return { weekday, time: null, minutes: 24 * 60 }
  const [h, m] = time.split(":").map(Number)
  if (lateNight === "next_day" && h >= 24) {
    return { weekday: (weekday % 7) + 1, time: `${pad2(h - 24)}:${pad2(m)}`, minutes: (h - 24) * 60 + m }
  }
  return { weekday, time, minutes: h * 60 + m }
}
