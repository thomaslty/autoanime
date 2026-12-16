// The sidebar's Unmatched folders and its match pop-up, against the running app (docker compose up). What is in /media, and
// what TMDB and the AI answer, are set with page.route on those endpoints.
import { expect, test } from "@playwright/test"

const SHOTS = "test/screenshots/duplicate-media"

const ORB = { folder: "Orb - On the Movements of the Earth (2024) [tvdb-421583]", files: 25, seasons: [{ number: 1, files: 25 }], noSeason: 0, unread: 0 }
const HUNDRED = { folder: "[DBD-Raws][超超超超超喜欢你的100个女孩子][01-12TV全集][1080P]", files: 12, seasons: [], noSeason: 12, unread: 0 }

const season = (number, episodeCount, airDate) => ({ number, episodeCount, airDate })
const show = (tmdbId, nameZh, nameOriginal, firstAirYear, seasons, inLibrary = null) =>
  ({ tmdbId, nameZh, nameOriginal, nameEn: "", firstAirYear, overview: "", posterUrl: null, hue: tmdbId % 360, seasons, status: "ended", inLibrary })
const SHOWS = {
  orb: show(204635, "地。-關於地球的運動-", "チ。 -地球の運動について-", 2024, [season(1, 25, "2024-10-05")]),
  hundred: show(223564, "超超超超超喜歡你的100個女朋友", "君のことが大大大大大好きな100人の彼女", 2023, [season(1, 12, "2023-10-08"), season(2, 12, "2025-01-12")]),
  other: show(30984, "BLEACH 死神", "BLEACH", 2004, [season(1, 20, "2004-10-05")]),
}
const AI = { state: "answered", name: SHOWS.hundred.nameOriginal, confidence: 0.98, reason: "资料夹名称是这部动画的简体中文译名，12 集和第一季一样。", candidates: [SHOWS.hundred] }

const shot = async (page, name) => {
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

/** Answers for the folder endpoints; `matched` gets what Match sent. `ai` may be a promise, held until it resolves. */
async function answer(page, { folders = [ORB, HUNDRED], code, ai, search = [], language } = {}) {
  const left = [...folders]
  const matched = []
  if (language) await page.route("**/api/settings", async (r) => r.fulfill({ json: { ...(await (await r.fetch()).json()), language } }))
  await page.route("**/api/folders", (r) => r.fulfill({ json: left }))
  await page.route("**/api/folders/code?*", (r) => r.fulfill({ json: code }))
  await page.route("**/api/folders/ai", async (r) => r.fulfill({ json: await ai }))
  await page.route("**/api/tmdb/search?*", (r) => r.fulfill({ json: search }))
  await page.route("**/api/folders/match", (r) => {
    const body = r.request().postDataJSON()
    matched.push(body)
    const [f] = left.splice(left.findIndex((x) => x.folder === body.folder), 1)
    return r.fulfill({ json: { animeId: 1, linked: f.files, alreadyHad: 0, unread: 0 } })
  })
  return matched
}
const openMatch = async (page, i) => {
  await page.goto("/folders")
  await page.getByTestId("folder-row").nth(i).getByRole("button").click()
  return page.getByTestId("match-folder-dialog")
}
const row = (dialog, section, s) => dialog.getByTestId(`add-candidate-${section}-${s.tmdbId}`)

test("the sidebar's item lists the folders no show has; a folder found by its id is matched with one click and leaves the list", async ({ page }) => {
  const matched = await answer(page, { code: { by: "id", sure: true, candidates: [SHOWS.orb] } })
  await page.route("**/api/system/status", async (r) => r.fulfill({ json: { ...(await (await r.fetch()).json()), unmatchedFolders: 2 } }))
  await page.goto("/")
  const item = page.getByRole("link", { name: "Unmatched folders" })
  await expect(page.getByRole("listitem").filter({ has: item })).toContainText("2")
  await item.click()
  await expect(page).toHaveURL(/\/folders$/)
  await expect(page.getByTestId("folder-row")).toHaveCount(2)
  await expect(page.getByTestId("folder-row").nth(0)).toContainText("Season 1 · 25 videos")
  await expect(page.getByTestId("folder-row").nth(1)).toContainText("12 videos · 12 don't say their season")
  await shot(page, "folders-list")

  await page.getByTestId("folder-row").nth(0).getByRole("button", { name: "Match" }).click()
  const dialog = page.getByTestId("match-folder-dialog")
  await expect(dialog).toContainText("By the id in the folder's name")
  await expect(row(dialog, "code", SHOWS.orb).getByRole("radio")).toBeChecked()
  await expect(dialog.getByTestId("folder-ask-ai")).toBeEnabled() // code is sure, so the AI waits to be asked
  await expect(dialog.getByTestId("folder-season")).toHaveCount(0) // the files say Season 1, and Orb has one
  await shot(page, "match-by-id")
  await dialog.getByTestId("folder-submit").click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText("25 episodes of “地。-關於地球的運動-” are in your library")).toBeVisible()
  await expect(page.getByTestId("folder-row")).toHaveCount(1)
  await shot(page, "matched")
  expect(matched).toEqual([{ folder: ORB.folder, tmdbId: 204635, seasonNumber: null }])
})

test("when code finds nothing the AI is asked by itself, and its show is picked with the season you choose", async ({ page }) => {
  let reply
  const matched = await answer(page, { code: { by: null, sure: false, candidates: [] }, ai: new Promise((r) => (reply = r)), search: [SHOWS.other] })
  const dialog = await openMatch(page, 1)
  await expect(dialog.getByTestId("folder-code")).toContainText("No id TMDB knows in the name")
  await expect(dialog.getByTestId("folder-ai")).toContainText("Asking the AI")
  await expect(dialog.getByTestId("folder-submit")).toBeDisabled()
  await shot(page, "match-ai-asking")

  reply(AI)
  const ai = row(dialog, "ai", SHOWS.hundred)
  await expect(ai.getByRole("radio")).toBeChecked()
  await expect(ai).toContainText("AI 98%")
  await expect(ai).toContainText(AI.reason)
  await expect(dialog.getByTestId("folder-season")).toContainText("12 ep")
  await shot(page, "match-ai-answered")
  await dialog.getByTestId("folder-season").click()
  await page.getByRole("option").nth(1).click()
  await dialog.getByTestId("folder-submit").click()
  await expect(dialog).toHaveCount(0)
  expect(matched).toEqual([{ folder: HUNDRED.folder, tmdbId: 223564, seasonNumber: 2 }])
})

test("what you pick stays when the AI answers later, and your own search wins over code's show", async ({ page }) => {
  let reply
  const matched = await answer(page, {
    code: { by: "title", sure: false, candidates: [SHOWS.orb] }, ai: new Promise((r) => (reply = r)), search: [SHOWS.other, SHOWS.orb],
  })
  const dialog = await openMatch(page, 0)
  await expect(dialog).toContainText("By the title in the folder's name")
  await expect(row(dialog, "code", SHOWS.orb).getByRole("radio")).not.toBeChecked() // not sure: nothing picked for you
  await dialog.getByPlaceholder(/Any name/).fill("bleach")
  await dialog.getByRole("button", { name: "Search", exact: true }).click()
  await row(dialog, "search", SHOWS.other).click()
  reply({ ...AI, candidates: [SHOWS.orb] })
  await expect(row(dialog, "ai", SHOWS.orb)).toBeVisible()
  // the same show is in three lists: only the one you clicked is picked
  await expect(dialog.getByRole("radio", { checked: true })).toHaveCount(1)
  await expect(row(dialog, "search", SHOWS.other).getByRole("radio")).toBeChecked()
  await shot(page, "match-your-own")
  await dialog.getByTestId("folder-submit").click()
  await expect(dialog).toHaveCount(0)
  expect(matched).toEqual([{ folder: ORB.folder, tmdbId: 30984, seasonNumber: null }])
})

test("the AI off, and the AI naming nothing, each say so and leave code and the search", async ({ page }) => {
  await answer(page, { code: { by: null, sure: false, candidates: [] }, ai: { state: "off", name: null, confidence: null, reason: null, candidates: [] }, search: [SHOWS.hundred] })
  let dialog = await openMatch(page, 1)
  await expect(dialog.getByTestId("folder-ai")).toContainText("The AI is off in Settings.")
  await dialog.getByPlaceholder(/Any name/).fill("100 girlfriends")
  await dialog.getByRole("button", { name: "Search", exact: true }).click()
  await expect(row(dialog, "search", SHOWS.hundred).getByRole("radio")).toBeChecked() // nothing else was found
  await shot(page, "match-ai-off")

  await page.route("**/api/folders/ai", (r) => r.fulfill({ json: { state: "silent", name: null, confidence: null, reason: null, candidates: [] } }))
  dialog = await openMatch(page, 1)
  await expect(dialog.getByTestId("folder-ai")).toContainText("The AI could not name this show.")
  await shot(page, "match-nothing-found")
})

test("files with a season the show lacks ask which season they are", async ({ page }) => {
  const matched = await answer(page, { folders: [{ ...ORB, seasons: [{ number: 4, files: 25 }] }], code: { by: "id", sure: true, candidates: [SHOWS.orb] } })
  const dialog = await openMatch(page, 0)
  await expect(dialog).toContainText("This show has no season with the files' number")
  await shot(page, "match-season-the-show-lacks")
  await dialog.getByTestId("folder-submit").click()
  await expect(dialog).toHaveCount(0)
  expect(matched).toEqual([{ folder: ORB.folder, tmdbId: 204635, seasonNumber: 1 }])
})

test("no folder left, and /media away", async ({ page }) => {
  await answer(page, { folders: [] })
  await page.goto("/folders")
  await expect(page.getByText("Every folder in /media belongs to a show in My anime")).toBeVisible()
  await shot(page, "folders-empty")
  await page.route("**/api/folders", (r) => r.fulfill({ status: 503, json: { code: "library_unreachable", detail: null } }))
  await page.goto("/folders")
  await expect(page.getByText("The library can't be reached right now")).toBeVisible()
  await shot(page, "folders-media-away")
})

test("the page and the pop-up in Traditional Chinese", async ({ page }) => {
  await answer(page, { language: "zh-TW", code: { by: null, sure: false, candidates: [] }, ai: AI })
  await page.goto("/folders")
  await expect(page.getByRole("link", { name: "未對應資料夾" })).toBeVisible()
  await expect(page.getByTestId("folder-row").nth(1)).toContainText("12 部影片 · 12 部的檔名沒有寫第幾季")
  await shot(page, "folders-list-zh")
  await page.getByTestId("folder-row").nth(1).getByRole("button", { name: "對應" }).click()
  await expect(row(page.getByTestId("match-folder-dialog"), "ai", SHOWS.hundred)).toContainText("AI 判斷 98%")
  await shot(page, "match-ai-answered-zh")
})
