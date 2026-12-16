// The Schedule's tile of a show you have, against the running app (docker compose up): another season already in /media is
// said on the tile, so a new season never looks like a new show.
import { expect, test } from "@playwright/test"

const SHOTS = "test/screenshots/duplicate-media"

/** The app's own wall, with the first tiles in the states a given library would give them. */
async function wallWith(page, statuses) {
  await page.route(/\/api\/schedule\/\d{4}-\d{2}$/, async (route) => {
    const wall = await (await route.fetch()).json()
    wall.entries.sort((a, b) => a.bangumiId - b.bangumiId)
    statuses.forEach((status, i) => (wall.entries[i].status = status))
    await route.fulfill({ json: wall })
  })
  await page.goto("/")
  const ids = await page.evaluate(async () => {
    const seasons = await (await fetch("/api/schedule/seasons")).json()
    const wall = await (await fetch(`/api/schedule/${seasons.find((s) => s.current).key}`)).json()
    return wall.entries.map((e) => e.bangumiId)
  })
  return ids.slice(0, statuses.length)
}

test("a tile says which other seasons are in the library, and opens the show you have", async ({ page, request }) => {
  const { items } = await (await request.get("/api/anime")).json()
  const mine = { animeId: items[0].id, seasonNumber: 2 }
  const tracked = { tracked: true, ...mine, owned: 0, aired: 2, total: 12, attention: null, downloading: false, newThisWeek: false }
  const ids = await wallWith(page, [
    { tracked: false, ...mine, seasonsInLibrary: [1] },
    { ...tracked, seasonsInLibrary: [1, 2, 3, 5] },
    { ...tracked, owned: 3, seasonsInLibrary: [1] },
    { tracked: false, added: true, ...mine, seasonsInLibrary: [1, 2] },
    { tracked: false },
  ])
  const tag = (i) => page.getByTestId(`tile-seasons-${ids[i]}`)
  await expect(tag(0)).toHaveText("S1 in library", { timeout: 60000 })
  await expect(tag(1)).toHaveText("S1–S3, S5 in library") // three or more in a row are a range
  await expect(tag(2)).toHaveCount(0) // this season has files, which its 3/12 already says
  await expect(page.getByTestId(`tile-added-${ids[3]}`)).toHaveText("Added")
  await expect(tag(3)).toHaveText("S1, S2 in library")
  await expect(tag(4)).toHaveCount(0)
  await page.waitForTimeout(800)
  for (const i of [0, 1, 2, 3, 4]) await page.getByTestId(`tile-${ids[i]}`).screenshot({ path: `${SHOTS}/tile-${i + 1}.png` })

  // a season you don't track of a show you have: its own page, not Add show
  await page.getByTestId(`tile-${ids[0]}`).click()
  await expect(page).toHaveURL(new RegExp(`/anime/${mine.animeId}\\?season=2$`))
})

test("the tag in Traditional Chinese", async ({ page, request }) => {
  const { items } = await (await request.get("/api/anime")).json()
  await page.route("**/api/settings", async (route) => route.fulfill({ json: { ...(await (await route.fetch()).json()), language: "zh-TW" } }))
  const [id] = await wallWith(page, [{ tracked: false, animeId: items[0].id, seasonNumber: 2, seasonsInLibrary: [1] }])
  await expect(page.getByTestId(`tile-seasons-${id}`)).toHaveText("S1 已入庫", { timeout: 60000 })
  await page.waitForTimeout(800)
  await page.getByTestId(`tile-${id}`).screenshot({ path: `${SHOTS}/tile-1-zh.png` })
})
