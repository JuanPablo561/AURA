import { expect, test } from "@playwright/test";

import { testKey } from "../playwright.config";

test("simulates insulated heat diffusion and compares two times", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(testKey);
  await page.getByRole("button", { name: "Open my projects" }).click();
  await page.getByRole("link", { name: "Simulation" }).click();
  await expect(page.getByRole("heading", { name: "Heat diffusion" })).toBeVisible();
  await page.getByRole("button", { name: "Load synthetic example" }).click();
  await page.getByRole("button", { name: "Run simulation" }).click();

  const table = page.getByRole("table", { name: "Initial and selected temperatures by cell" });
  await expect(table.getByRole("columnheader", { name: "At 60 s (K)" })).toBeVisible();
  await expect(page.getByText("Conservation check passed")).toBeVisible();
  await expect(page.getByText(/Physical validation pending/)).toBeVisible();

  const rows = table.locator("tbody tr");
  await expect(rows).toHaveCount(4);
  const lastRow = rows.last();
  await expect(lastRow.getByRole("rowheader")).toHaveText("0.00875");
  await expect(lastRow.getByRole("cell").first()).toHaveText("295");
  const selected = lastRow.getByRole("cell").last();
  const final = Number(await selected.textContent());
  expect(final).toBeGreaterThan(295);
  expect(final).toBeLessThan(305);
  const finalTemperatures = await table.locator("tbody td:last-child").allTextContents();
  expect(finalTemperatures.map(Number).reduce((sum, value) => sum + value, 0) / 4).toBeCloseTo(305, 3);

  await page.getByLabel("Comparison time").selectOption({ label: "30 s" });
  await expect(table.getByRole("columnheader", { name: "At 30 s (K)" })).toBeVisible();
  const midway = Number(await selected.textContent());
  expect(midway).toBeGreaterThan(295);
  expect(midway).toBeLessThan(final);

  await page.getByLabel("Initial temperatures").fill("310, 315, 300, 0");
  await page.getByRole("button", { name: "Run simulation" }).click();
  const form = page.getByRole("form", { name: "Simulation inputs" });
  await expect(form.getByRole("alert")).toContainText(/absolute temperatures/);
  await expect(table).toHaveCount(0);
});
