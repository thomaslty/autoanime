// The Schedule's split Sync button, against the running app (docker compose up): the arrow lists the four sites in
// order, and Sync goes down the list and says which site saved the season.
import { expect, test } from "@playwright/test"

test("the arrow lists the four schedule sites in order", async ({ page }) => {
  await page.goto("/")
  await page.getByTestId("schedule-sync-menu").click()
  const items = page.getByRole("menuitem")
  await expect(items).toHaveText([/bgm\.tv/, /bangumi-data/, /acgsecrets/, /syoboi/])
  await page.screenshot({ path: "test/screenshots/schedule-sync-spec-menu.png" })
})

test("Sync goes down the list and says which site saved the season", async ({ page }) => {
  test.setTimeout(90000)
  await page.goto("/")
  await page.getByTestId("schedule-sync-list").click()
  const toast = page.getByRole("status").filter({ hasText: /saved \d+ shows|did not answer|Couldn't load/ })
  await expect(toast).toBeVisible({ timeout: 60000 })
  await expect(toast).toContainText(/saved \d+ shows/)
  await expect(page.locator('[data-testid^="tile-"]').first()).toBeVisible()
  await page.screenshot({ path: "test/screenshots/schedule-sync-spec-toast.png" })
})
