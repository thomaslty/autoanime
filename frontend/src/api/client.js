// AutoAnime API client: the same names, arguments and return shapes the mockup's mock.js had,
// over fetch, plus live updates over Server-Sent Events (GET /api/events).

export class ApiError extends Error {
  /** @param {string} code  stable error code; the UI translates it */
  constructor(code, detail = {}) {
    super(code)
    this.code = code
    this.detail = detail
  }
}

/** The app's "now". */
export function now() {
  return new Date()
}

async function request(method, path, { body, query, form } = {}) {
  const url = new URL(path, window.location.origin)
  for (const [k, v] of Object.entries(query || {})) if (v !== undefined && v !== null) url.searchParams.set(k, v)
  let res
  try {
    res = await fetch(url, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    })
  } catch {
    throw new ApiError("network_error")
  }
  const data = await res.json().catch(() => null)
  if (res.status === 401) sessionEnded()
  if (!res.ok) throw new ApiError(data?.code || "unknown", data?.detail || {})
  return data
}

/** Signed out underneath (7 days passed, or signed out in another tab): to the sign-in page, then back to this page. */
function sessionEnded() {
  if (window.location.pathname === "/signin") return
  const here = window.location.pathname + window.location.search
  window.location.assign(`/signin?error=session_ended&next=${encodeURIComponent(here)}`)
}
const get = (path, query) => request("GET", path, { query })
const post = (path, body) => request("POST", path, { body })
const patch = (path, body) => request("PATCH", path, { body })
const put = (path, body) => request("PUT", path, { body })
const del = (path, query) => request("DELETE", path, { query })

/* Live events ------------------------------------------------------- */

const listeners = new Set()
let source = null
/** Live updates pushed by the backend: { type, payload }. */
export function subscribeEvents(listener) {
  listeners.add(listener)
  if (!source) {
    source = new EventSource("/api/events")
    source.onmessage = (m) => {
      let event
      try {
        event = JSON.parse(m.data)
      } catch {
        return
      }
      for (const l of listeners) l(event)
    }
    // A 401 closes the stream for good (a dropped connection only reconnects): signed out → the sign-in page.
    source.onerror = () => {
      if (source?.readyState !== EventSource.CLOSED) return
      source = null
      getMe().then((me) => me.signinEnabled && !me.user && sessionEnded()).catch(() => {})
    }
  }
  return () => listeners.delete(listener)
}

/* Sign-in ----------------------------------------------------------- */

/** Who is signed in, whether sign-in is on, and the languages this person sees; answers signed out too. */
export const getMe = () => get("/api/auth/me")
/** body: { language } and/or { titleLanguage } — this person's own; null goes back to the app's. */
export const updateMe = (body) => patch("/api/auth/me", body)
/** Off to Authentik, back on `next` signed in. Never resolves: the page is leaving. */
export function startSignIn(next = "/") {
  window.location.assign(`/api/auth/signin?next=${encodeURIComponent(next)}`)
  return new Promise(() => {})
}
export async function signOut() {
  await post("/api/auth/signout")
  window.location.assign("/signin?signed_out=1")
  return new Promise(() => {})
}

/* Requests ---------------------------------------------------------- */

/** An admin gets everyone's, a user their own; newest first. */
export const listRequests = () => get("/api/requests")
/** body: { bangumiId } or { tmdbId }; the same waiting request comes back when you ask twice. */
export const createRequest = (body) => post("/api/requests", body)
export const declineRequest = (id) => post(`/api/requests/${id}/decline`)

/* System ------------------------------------------------------------ */

export const getSystemStatus = () => get("/api/system/status")
export const retryMigration = () => post("/api/system/migration/retry")
export const dropLegacyTables = () => del("/api/system/legacy-tables")

/* 新番表 ------------------------------------------------------------ */

export const listScheduleSeasons = () => get("/api/schedule/seasons")
export const getScheduleWall = (key) => get(`/api/schedule/${key}`)
/** site: null (down the list, stopping at the first that answers) or "bgm_tv" | "bangumi_data" | "acgsecrets" | "syoboi" */
export const syncSchedule = (key, site = null) => post(`/api/schedule/${key}/sync`, { site })
export const syncSeasonSchedule = (seasonId, site = null) => post(`/api/seasons/${seasonId}/schedule-sync`, { site })
export const testScheduleSource = (site) => post("/api/settings/test-schedule-source", { site })
export const matchScheduleEntry = (bangumiId, q = null) => post(`/api/schedule/entries/${bangumiId}/match`, q ? { q } : undefined)

/* TMDB search, finder, track ---------------------------------------- */

export const searchTmdb = (q) => get("/api/tmdb/search", { q })
export const findSeasonReleases = (query) => post("/api/seasons/find-releases", query)
export const previewSeasonLink = (body) => post("/api/seasons/preview-link", body)
export const addAnime = (body) => post("/api/anime/add", body)
export const trackAnime = (body) => post("/api/anime", body)

/* Library ----------------------------------------------------------- */

export const listAnime = (filters = {}) => get("/api/anime", filters)
export const getAnime = (id) => get(`/api/anime/${id}`)
export const updateAnime = (id, body) => patch(`/api/anime/${id}`, body)
export const updateSeason = (seasonId, body) => patch(`/api/seasons/${seasonId}`, body)
export const addSeasonLink = (seasonId, link) => post(`/api/seasons/${seasonId}/links`, link)
export const updateSeasonLink = (linkId, body) => patch(`/api/links/${linkId}`, body)
export const removeSeasonLink = (linkId) => del(`/api/links/${linkId}`)
export const reorderSeasonLinks = (seasonId, linkIds) => post(`/api/seasons/${seasonId}/links/reorder`, { linkIds })
export const getLinkSubgroup = (linkId) => get(`/api/links/${linkId}/subgroup`)
export const setLinkSubgroup = (linkId, body) => post(`/api/links/${linkId}/subgroup`, body)
export const checkSeasonNow = (seasonId) => post(`/api/seasons/${seasonId}/check`)

/* Episodes ---------------------------------------------------------- */

export const downloadEpisode = (id) => post(`/api/episodes/${id}/download`)
export const listEpisodeReleases = (id) => get(`/api/episodes/${id}/releases`)
/** body: { releaseId } | { magnet } | { torrentFile: File } */
export function setEpisodeRelease(id, body) {
  if (body.torrentFile) {
    const form = new FormData()
    form.append("torrent", body.torrentFile)
    return request("PUT", `/api/episodes/${id}/release`, { form })
  }
  return put(`/api/episodes/${id}/release`, body)
}
export const skipEpisode = (id, skip = true) => post(`/api/episodes/${id}/skip`, { skip })
/** body: { subtitle } — a subtitle_choice code, or null to follow the season */
export const updateEpisode = (id, body) => patch(`/api/episodes/${id}`, body)
export const deleteEpisodeFile = (id) => del(`/api/episodes/${id}/file`)
export const redownloadEpisode = (id) => post(`/api/episodes/${id}/redownload`)
export const keepEpisodeFile = (id) => post(`/api/episodes/${id}/media/keep`)
export const retryEpisodeMedia = (id) => post(`/api/episodes/${id}/media/retry`)

/* Backfill (collections) -------------------------------------------- */

export const listCollections = ({ tmdbId, seasonNumber } = {}) => get("/api/collections", { tmdbId, seasonNumber })
export const getCollection = (id) => get(`/api/collections/${id}`)
/** body: { releaseId } | { url (a dmhy topic or a magnet) or torrentFile: File, tmdbId, seasonNumber, overrideAllFiles } */
export function addCollection(body) {
  if (body.torrentFile) {
    const form = new FormData()
    form.append("torrentFile", body.torrentFile)
    if (body.tmdbId != null) form.append("tmdbId", body.tmdbId)
    if (body.seasonNumber != null) form.append("seasonNumber", body.seasonNumber)
    form.append("overrideAllFiles", body.overrideAllFiles ? "true" : "false")
    return request("POST", "/api/collections", { form })
  }
  return post("/api/collections", body)
}
/** Backfill's search for one season; onStep(steps) gets each step as the backend sends it (`backfill.step`). */
export function findCollections(seasonId, onStep) {
  const off = subscribeEvents((e) => e.type === "backfill.step" && e.payload.seasonId === seasonId && onStep(e.payload.steps))
  return post(`/api/seasons/${seasonId}/find-collections`).finally(off)
}
export const updateCollection = (id, body) => patch(`/api/collections/${id}`, body)
export const startCollection = (id) => post(`/api/collections/${id}/start`)
export const removeCollection = (id, deleteData = true) => del(`/api/collections/${id}`, { deleteData })
export const retryCollectionFile = (id, fileId) => post(`/api/collections/${id}/files/${fileId}/retry`)
export const repickCollectionFile = (id, fileId, subtitle) => post(`/api/collections/${id}/files/${fileId}/subtitle`, { subtitle })
export const keepCollectionFile = (id, fileId) => post(`/api/collections/${id}/files/${fileId}/keep`)

/* Downloads --------------------------------------------------------- */

export const listDownloads = () => get("/api/downloads")
/** A live torrent event (partial) merged into a downloads row, with ratio and time left worked out. */
export function torrentToRow(t) {
  const ratio = t.sizeBytes ? (t.uploadedBytes || 0) / t.sizeBytes : 0
  const etaSeconds = t.state === "downloading" && t.downRate ? Math.round(((1 - t.progress) * t.sizeBytes) / t.downRate) : null
  return { ...t, ratio, etaSeconds }
}
export const pauseDownload = (id) => post(`/api/downloads/${id}/pause`)
export const resumeDownload = (id) => post(`/api/downloads/${id}/resume`)
export const retryDownload = (id) => post(`/api/downloads/${id}/retry`)
export const removeDownload = (id, deleteData = false) => del(`/api/downloads/${id}`, { deleteData })

/* Queues ------------------------------------------------------------ */

export const getQueues = () => get("/api/queues")
export const listJobs = ({ queue = "all", status = "all" } = {}) => get("/api/jobs", { queue, status })
export const retryJob = (id) => post(`/api/jobs/${id}/retry`)
export const cancelJob = (id) => post(`/api/jobs/${id}/cancel`)

/* Settings and subgroups -------------------------------------------- */

export const getSettings = () => get("/api/settings")
export const updateSettings = (body) => patch("/api/settings", body)
export const testLlm = () => post("/api/settings/test-llm")
export const testTmdbKey = () => post("/api/settings/test-tmdb")
export const testJellyfin = () => post("/api/settings/test-jellyfin")
export const testMediaTools = () => post("/api/settings/test-media")
export const getJellyfinLibraries = () => get("/api/settings/jellyfin-libraries")
export const checkPath = (path) => post("/api/settings/check-path", { path })

export const listSubgroups = () => get("/api/subgroups")
export const reorderSubgroups = (ids) => put("/api/subgroups/order", { ids })
export const saveSubgroup = (body) => (body.id ? patch(`/api/subgroups/${body.id}`, body) : post("/api/subgroups", body))
export const deleteSubgroup = (id) => del(`/api/subgroups/${id}`)
export const testSubgroupPattern = (pattern) => post("/api/subgroups/test-pattern", { pattern })
