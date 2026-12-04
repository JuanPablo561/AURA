import { expect, test, type Page } from "@playwright/test";

import { testKey } from "../playwright.config";

async function signIn(page: Page) {
  await page.getByLabel("API key", { exact: true }).fill(testKey);
  await page.getByRole("button", { name: "Open my projects" }).click();
  await expect(page.getByRole("link", { name: "What works" })).toBeVisible();
}

test("rejects an invalid key and opens the projects workspace with a valid key", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill("invalid-browser-test-key");
  await page.getByRole("button", { name: "Open my projects" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "The API did not accept this key." }),
  ).toBeVisible();
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Projects", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Forget API key" }).click();
  await expect(page.getByRole("heading", { name: "Enter your API key" })).toBeVisible();
});

test("creates, renames and deletes a project", async ({ page }) => {
  await page.goto("/");
  await signIn(page);
  await page.getByLabel("Name", { exact: true }).fill("Browser test project");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.getByRole("link", { name: "Browser test project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Browser test project" })).toBeVisible();

  await page.getByText("Rename project", { exact: true }).click();
  await page.getByLabel("Project name").fill("Renamed browser project");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByRole("heading", { name: "Renamed browser project" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Renamed browser project" })).toBeVisible();

  await page.getByRole("button", { name: "Delete this project…" }).click();
  await page.getByRole("button", { name: "Delete project", exact: true }).click();
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("link", { name: "Renamed browser project" })).toHaveCount(0);
  await expect(page.getByText("You have no projects yet.", { exact: false })).toBeVisible();
});

test("fits the synthetic rheology example on a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await signIn(page);
  await page.getByRole("link", { name: "Rheology" }).click();
  await expect(page).toHaveURL("/rheology");
  await page.getByRole("button", { name: "Load synthetic example" }).click();
  const response = page.waitForResponse(
    (response) => response.url().endsWith("/sis/api/v1/rheology/fit"),
  );
  await page.getByRole("button", { name: "Fit models" }).click();
  expect((await response).ok()).toBe(true);
  const results = page.getByRole("region", { name: "Model comparison" });
  await expect(results.getByText("Synthetic data", { exact: true })).toBeVisible();
  const powerLaw = results.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Power law", exact: true }),
  });
  await powerLaw.getByText("Power law fit details", { exact: true }).click();
  await expect(powerLaw.getByRole("columnheader", { name: "Parameter" })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBe(true);
});
