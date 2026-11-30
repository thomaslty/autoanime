import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react"
import { messages } from "./messages"

// Small in-house i18n: English is the default UI, zh-TW the fallback for missing keys.
// Show titles have their own language (default Traditional Chinese): `title(anime)`.
// `t("wall.title", { year: 2026 })` → "2026年10月新番表"

const I18nContext = createContext(null)

function lookup(dict, key) {
  return key.split(".").reduce((node, part) => (node && typeof node === "object" ? node[part] : undefined), dict)
}

export function I18nProvider({ initialLanguage = "en", initialTitleLanguage = "zh-TW", children }) {
  const [language, setLanguage] = useState(initialLanguage)
  const [titleLanguage, setTitleLanguage] = useState(initialTitleLanguage)

  useEffect(() => {
    document.documentElement.lang = language === "en" ? "en" : "zh-Hant-TW"
  }, [language])

  const t = useCallback(
    (key, vars = {}) => {
      const raw = lookup(messages[language], key) ?? lookup(messages["zh-TW"], key) ?? key
      if (typeof raw !== "string") return raw
      return raw.replace(/\{(\w+)\}/g, (_, name) => (vars[name] ?? `{${name}}`))
    },
    [language],
  )

  // A show without a name in the chosen language falls back to its Traditional Chinese name.
  const title = useCallback(
    (show) => {
      if (!show) return ""
      if (titleLanguage === "ja") return show.nameOriginal || show.nameJa || show.nameZh
      if (titleLanguage === "en") return show.nameEn || show.nameZh
      return show.nameZh
    },
    [titleLanguage],
  )

  const value = useMemo(() => ({ t, language, setLanguage, title, titleLanguage, setTitleLanguage }), [t, language, title, titleLanguage])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useT() {
  return useContext(I18nContext)
}
