import { useCallback, useEffect, useRef, useState } from "react"
import { subscribeEvents } from "@/api/client"

/** Load data from an API call; `reload()` re-runs it, `setData` patches it locally. */
export function useApi(fn, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const seq = useRef(0)

  const reload = useCallback(
    async ({ quiet = false } = {}) => {
      const mine = ++seq.current
      if (!quiet) setLoading(true)
      setError(null)
      try {
        const result = await fn()
        if (mine === seq.current) setData(result)
      } catch (e) {
        if (mine === seq.current) setError(e)
      } finally {
        if (mine === seq.current) setLoading(false)
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    deps,
  )

  // React's StrictMode runs this effect twice on mount in development; load once per `reload`.
  const started = useRef(null)
  useEffect(() => {
    if (started.current === reload) return
    started.current = reload
    reload()
  }, [reload])

  return { data, error, loading, reload, setData }
}

/** Live events (SSE in the product). */
export function useEvents(handler) {
  const ref = useRef(handler)
  useEffect(() => {
    ref.current = handler
  })
  useEffect(() => subscribeEvents((e) => ref.current(e)), [])
}

/** Run an action with a pending flag. */
export function useAction() {
  const [pending, setPending] = useState(null)
  const run = useCallback(async (key, fn) => {
    setPending(key)
    try {
      return await fn()
    } finally {
      setPending(null)
    }
  }, [])
  return { pending, run }
}

/** The app clock, ticking every 30 s. */
export function useNow(now) {
  const [value, setValue] = useState(now())
  useEffect(() => {
    const id = setInterval(() => setValue(now()), 30_000)
    return () => clearInterval(id)
  }, [now])
  return value
}
