// The Subtitles pick on the show page, against the running app (docker compose up): the season card sets every
// episode, one episode's dropdown picks its own and keeps it after a reload, and its link goes back to the season.
import { expect, test } from "@playwright/test"

const TRADITIONAL = "Burn in the Traditional track"
const SIMPLIFIED = "Burn in the Simplified track → 繁化姬"
const KEEP = "Keep as downloaded (no burn-in)"
const LABEL = { "track:zh-Hant": TRADITIONAL, "track:zh-Hans": SIMPLIFIED, keep: KEEP }

/** A show with one season whose release titles name no subtitle track, and an episode in it that is not skipped. */
async function findShow(request) {
  const { items } = await (await request.get("/api/anime")).json()
  for (const item of items) {
    const show = await (await request.get(`/api/anime/${item.id}`)).json()
    const season = show.seasons.length === 1 ? show.seasons[0] : null
    const ep = season?.subtitleLanguages.length === 0 && season.episodes.find((e) => !["skipped", "removed"].includes(e.state))
    if (ep) return { show, season, ep }
  }
  throw new Error("no show with one season whose titles name no subtitle track")
}

let found
test.afterEach(async ({ request }) => {
  if (!found) return
  await request.patch(`/api/episodes/${found.ep.id}`, { data: { subtitle: found.ep.subtitle } })
  await request.patch(`/api/seasons/${found.season.id}`, { data: { subtitle: found.season.subtitle } })
})

test("a season nothing is known about shows its pick and offers every kind", async ({ page, request }) => {
  const { show, season } = await findShow(request)
  await page.goto(`/anime/${show.id}`)
  const pick = page.getByTestId("season-subtitle")
  await expect(pick).toHaveText(LABEL[season.subtitle])
  await pick.click()
  await expect(page.getByRole("option")).toHaveText([TRADITIONAL, SIMPLIFIED, KEEP])
  await page.screenshot({ path: "test/screenshots/finder-subtitles-spec-season-list.png" })
})

test("a release that names no track inside the file tracks the season with the Traditional burn-in, not Keep", async ({ page }) => {
  test.setTimeout(120000)
  // every group found reads as burned in, like ANi's [CHT]; the Track box shows no Subtitles box for it
  await page.route("**/api/seasons/find-releases", async (route) => {
    const body = await (await route.fetch()).json()
    for (const c of body.candidates) Object.assign(c, { subtitleSource: "burned_in", subtitleLanguages: ["zh-Hant"], subtitleReadBy: "code" })
    await route.fulfill({ json: body })
  })
  let sent
  await page.route("**/api/anime", async (route) => {
    if (route.request().method() !== "POST") return route.fallback()
    sent = route.request().postDataJSON()
    await route.fulfill({ status: 500, json: { code: "unknown", detail: {} } })
  })
  await page.goto("/search?q=" + encodeURIComponent("黑色五葉草"))
  await page.getByTestId("tmdb-search").press("Enter")
  const result = page.getByTestId("result-73223")
  await result.getByRole("button", { name: /^Track/ }).click()   // "Track", or "Track another season" once a season is in the library
  const dialog = page.getByTestId("track-dialog")
  await dialog.getByRole("combobox").filter({ hasText: /Season \d/ }).first().click()
  await page.getByRole("option", { name: /^Season 2\b/ }).first().click()
  await page.getByTestId("track-next").click()
  await expect(page.locator('[data-testid^="candidate-c-"]').first()).toBeVisible({ timeout: 90000 })
  await expect(page.getByTestId("subtitle-pick")).toHaveCount(0)
  await page.getByTestId("track-next").click()
  await page.getByTestId("track-submit").click()
  await expect.poll(() => sent?.subtitle).toBe("track:zh-Hant")
})

test("the season sets every episode, and one episode picks its own until you go back", async ({ page, request }) => {
  found = await findShow(request)
  const { show, ep } = found
  const row = page.getByTestId(`ep-sub-${ep.number}`)
  const reset = page.getByTestId(`ep-sub-reset-${ep.number}`)
  await page.goto(`/anime/${show.id}`)
  await page.getByTestId("season-subtitle").click()
  await page.getByRole("option", { name: KEEP, exact: true }).click()
  await expect(page.getByTestId("season-subtitle")).toHaveText(KEEP)
  await expect(row).toHaveText(`Season · ${KEEP}`)

  await row.click()
  await page.getByRole("option", { name: TRADITIONAL, exact: true }).click()
  await expect(row).toHaveText(TRADITIONAL)
  await expect(reset).toBeVisible()
  await page.screenshot({ path: "test/screenshots/finder-subtitles-spec-episode-pick.png" })

  await page.reload()
  await expect(page.getByTestId("season-subtitle")).toHaveText(KEEP)
  await expect(row).toHaveText(TRADITIONAL)

  await reset.click()
  await expect(row).toHaveText(`Season · ${KEEP}`)
  await expect(reset).toHaveCount(0)
  await page.screenshot({ path: "test/screenshots/finder-subtitles-spec-back-to-season.png" })
})
