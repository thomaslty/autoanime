// Untracked seasons and Add show, against the running app with real TMDB and TheTVDB (docker compose up): a Schedule tile
// nobody added opens Add show, the page lists every TheTVDB season with Untracked ones, Track Season N tracks one at once, with no
// pop-up, and a Search result adds the show and opens it.
import { expect, test } from "@playwright/test"

const SHOTS = "test/screenshots/untracked-seasons"
const TEMPAL = 657656 // 裝備我最強 (テムパル～アイテムの力～) on the October 2026 Schedule
const OVERGEARED = 324502

test.describe.configure({ mode: "serial" })

const shot = async (page, name) => {
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

test("a Schedule tile nobody added goes through Add show, then its page, then Track", async ({ page }) => {
  test.setTimeout(240000)
  await page.goto("/")
  const tile = page.getByTestId(`tile-${TEMPAL}`)
  await tile.scrollIntoViewIfNeeded()
  await shot(page, "01-schedule")
  await tile.click()
  await expect(page.getByTestId("add-show-dialog")).toBeVisible()
  await shot(page, "02-add-matching")
  const best = page.getByTestId(`add-candidate-${OVERGEARED}`).first()
  await expect(best).toBeVisible({ timeout: 60000 })
  await expect(best).toContainText("Best match")
  await shot(page, "03-add-match")

  await page.getByTestId("add-search").fill("テムパル")
  await page.getByTestId("add-search-go").click()
  await expect(page.getByTestId("add-search-results").getByTestId(`add-candidate-${OVERGEARED}`)).toBeVisible({ timeout: 60000 })
  await page.getByTestId("add-search-results").getByTestId(`add-candidate-${OVERGEARED}`).click()
  await expect(page.getByTestId("add-season")).toContainText("Season 1")
  await shot(page, "04-add-searched-picked")

  await page.getByTestId("add-submit").click()
  await expect(page.getByTestId("untracked-panel")).toBeVisible({ timeout: 60000 })
  await expect(page).toHaveURL(/\/anime\/\d+\?season=1/)
  await expect(page.getByTestId("season-tab-1")).toContainText("Untracked")
  await expect(page.getByTestId("no-season-tracked")).toBeVisible()
  await expect(page.getByTestId("backfill-season")).toHaveCount(0)
  await shot(page, "05-page-untracked")

  await page.getByRole("link", { name: "Schedule", exact: true }).first().click()
  await expect(page.getByTestId(`tile-added-${TEMPAL}`)).toBeVisible({ timeout: 30000 })
  await page.getByTestId(`tile-${TEMPAL}`).scrollIntoViewIfNeeded()
  await shot(page, "06-schedule-tile-added")

  await page.getByTestId(`tile-${TEMPAL}`).click()
  await expect(page.getByTestId("untracked-panel")).toBeVisible({ timeout: 30000 })

  // a Track that fails says so and leaves the season as it was
  await page.route("**/api/anime", (route) =>
    route.request().method() === "POST" ? route.fulfill({ status: 502, json: { code: "tmdb_unreachable", detail: {} } }) : route.fallback())
  await page.getByTestId("track-season").click()
  await expect(page.getByText("Couldn't reach TMDB").first()).toBeVisible()
  await expect(page.getByTestId("untracked-panel")).toBeVisible()
  await expect(page.getByTestId("track-season")).toBeEnabled()
  await shot(page, "07-track-failed")
  await page.unroute("**/api/anime")

  // Track tracks the season at once: no pop-up, nothing queued, the Traditional burn-in, and Backfill is there
  const tracked = page.waitForResponse((r) => r.url().endsWith("/api/anime") && r.request().method() === "POST")
  await page.getByTestId("track-season").click()
  expect((await (await tracked).json()).queued).toBe(0)
  await expect(page.getByTestId("untracked-panel")).toBeHidden({ timeout: 60000 })
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(page.getByTestId("season-tab-1")).toContainText(/0\/\d+/)
  await expect(page.getByTestId("backfill-season")).toContainText("Backfill season 1")
  await expect(page.getByTestId("season-subtitle")).toHaveText("Burn in the Traditional track")
  await expect(page.getByTestId("attention")).toContainText("press Backfill for the whole season")
  await shot(page, "10-page-tracked")

  await page.getByRole("link", { name: "Schedule", exact: true }).first().click()
  await expect(page.getByTestId(`tile-added-${TEMPAL}`)).toHaveCount(0, { timeout: 30000 })
  await page.getByTestId(`tile-${TEMPAL}`).scrollIntoViewIfNeeded()
  await shot(page, "11-schedule-tile-tracked")
})

test("a Search result adds the show and opens its page, where an older season shows Untracked", async ({ page }) => {
  test.setTimeout(240000)
  await page.goto("/search")
  await page.getByTestId("tmdb-search").fill("野生的大魔王出現了")
  await page.keyboard.press("Enter")
  const result = page.locator('[data-testid^="result-"]').first()
  await expect(result).toBeVisible({ timeout: 60000 })
  await expect(page.getByRole("button", { name: /^Track/ })).toHaveCount(0)
  await result.hover()
  await shot(page, "12-search-results")
  await result.click()
  await expect(page.getByTestId("untracked-panel")).toBeVisible({ timeout: 60000 })
  await expect(page.getByTestId("season-tab-1")).toContainText("Untracked")
  await expect(page.getByTestId("season-tab-2")).toContainText("Untracked")
  await shot(page, "13-search-opened-last-season")

  // the 245 bug: Season 2 tracked, Season 1 shows as Untracked beside it
  await page.getByTestId("season-tab-2").click()
  await page.getByTestId("track-season").click()
  await expect(page.getByTestId("untracked-panel")).toBeHidden({ timeout: 60000 })
  await expect(page.getByTestId("season-tab-2")).not.toContainText("Untracked")
  await shot(page, "14-season2-tracked")
  await page.getByTestId("season-tab-1").click()
  await expect(page.getByTestId("untracked-panel")).toBeVisible()
  await shot(page, "15-season1-untracked")
})

test("My anime lists a show added with no season tracked", async ({ page }) => {
  test.setTimeout(120000)
  await page.goto("/search")
  await page.getByTestId("tmdb-search").fill("葬送的芙莉蓮")
  await page.keyboard.press("Enter")
  const result = page.locator('[data-testid^="result-"]').first()
  await expect(result).toBeVisible({ timeout: 60000 })
  await result.click()
  await expect(page.getByTestId("untracked-panel")).toBeVisible({ timeout: 60000 })
  await page.getByRole("link", { name: "My anime", exact: true }).first().click()
  await expect(page.getByText("No season tracked").first()).toBeVisible({ timeout: 30000 })
  await shot(page, "16-my-anime-untracked-card")
})
