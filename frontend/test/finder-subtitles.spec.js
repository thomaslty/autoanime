// The Subtitles pick on the show page, against the running app (docker compose up): the season card sets every
// episode, one episode's dropdown picks its own and keeps it after a reload, and its link goes back to the season.
import { expect, test } from "@playwright/test"

const TRADITIONAL = "Burn in the Traditional track"
const SIMPLIFIED = "Burn in the Simplified track → 繁化姬"
const KEEP = "Keep as downloaded (no burn-in)"
const LABEL = { "track:zh-Hant": TRADITIONAL, "track:zh-Hans": SIMPLIFIED, keep: KEEP }

/** A show with one tracked season whose release titles name no subtitle track, and an episode in it that is not skipped. */
async function findShow(request) {
  const { items } = await (await request.get("/api/anime")).json()
  for (const item of items) {
    const show = await (await request.get(`/api/anime/${item.id}`)).json()
    const tracked = show.seasons.filter((s) => s.tracked)
    const season = tracked.length === 1 ? tracked[0] : null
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
  await page.goto(`/anime/${show.id}?season=${season.number}`)
  const pick = page.getByTestId("season-subtitle")
  await expect(pick).toHaveText(LABEL[season.subtitle])
  await pick.click()
  await expect(page.getByRole("option")).toHaveText([TRADITIONAL, SIMPLIFIED, KEEP])
  await page.screenshot({ path: "test/screenshots/finder-subtitles-spec-season-list.png" })
})

test("the season sets every episode, and one episode picks its own until you go back", async ({ page, request }) => {
  found = await findShow(request)
  const { show, season, ep } = found
  const row = page.getByTestId(`ep-sub-${ep.number}`)
  const reset = page.getByTestId(`ep-sub-reset-${ep.number}`)
  await page.goto(`/anime/${show.id}?season=${season.number}`)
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
