// The Schedule's season switch, against the running app (docker compose up): right after you pick another season the
// title says that season, and skeleton boxes stand in for the tiles until its shows arrive.
import { expect, test } from "@playwright/test"

const SHOTS = "test/screenshots/schedule-season-switch"

test("switching season shows skeleton boxes until that season's shows arrive", async ({ page }) => {
  test.setTimeout(120000)
  await page.goto("/")
  const tiles = page.locator('[data-testid^="tile-"]')
  const boxes = page.locator('[data-slot="skeleton"]')
  const title = page.getByRole("heading", { level: 1 })
  await expect(tiles.first()).toBeVisible({ timeout: 60000 })
  await expect(title).toHaveText("2026-10 season")

  // hold the next season's answer, so the page stays in its loading state until we let it through
  let release
  const held = new Promise((resolve) => (release = resolve))
  await page.route(/\/api\/schedule\/\d{4}-\d{2}$/, async (route) => {
    await held
    await route.continue()
  })
  await page.getByRole("button", { name: "Older season" }).click()
  await expect(title).toHaveText("2026-7 season")
  await expect(boxes.first()).toBeVisible()
  await expect(tiles).toHaveCount(0)
  await page.screenshot({ path: `${SHOTS}/01-loading.png` })

  release()
  await expect(tiles.first()).toBeVisible({ timeout: 60000 })
  await expect(boxes).toHaveCount(0)
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${SHOTS}/02-loaded.png` })
})
