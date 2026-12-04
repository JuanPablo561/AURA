// The Prediction screen in a real browser against the real API. SYNTHETIC example data.
import { expect, test } from "@playwright/test";

import { testKey } from "../playwright.config";

test("evaluates the synthetic example with whole groups held out", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(testKey);
  await page.getByRole("button", { name: "Open my projects" }).click();
  await page.getByRole("link", { name: "Prediction" }).click();
  await page.getByRole("button", { name: "Load synthetic example" }).click();

  await page.getByLabel("How the rows are related").selectOption("groups");
  const groups = page.getByLabel("Group of each row");
  await groups.fill(Array.from({ length: 15 }, (_, i) => `batch ${Math.floor(i / 2)}`).join("\n"));
  await page.getByRole("button", { name: "Evaluate and predict" }).click();
  await expect(page.getByText("the table has 16 rows and there are 15 groups", { exact: false })).toBeVisible();

  await groups.fill(Array.from({ length: 16 }, (_, i) => `batch ${Math.floor(i / 2)}`).join("\n"));
  await page.getByRole("button", { name: "Evaluate and predict" }).click();
  await expect(page.getByRole("heading", { name: "Model evaluation and predictions" })).toBeVisible();
  await expect(page.locator("strong", { hasText: "Synthetic data" })).toBeVisible();
  await expect(page.getByText(/Whole groups were held out: 2 of 8\./)).toBeVisible();
  // Listed with the limitations, which are collapsed until opened.
  await expect(page.getByText(/Whole groups were held out, so the test metrics describe/)).toBeAttached();

  await page.getByLabel("How the rows are related").selectOption("time");
  await page.getByRole("button", { name: "Evaluate and predict" }).click();
  await expect(page.getByText(/The latest rows were held out, and models were compared/)).toBeVisible();
});
