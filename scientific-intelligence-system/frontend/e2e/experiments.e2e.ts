// Datasets, frozen predictions, measurements, model data versions and monitoring, in a
// real browser against the real API (in-memory store). All data here are SYNTHETIC and
// generated from a fixed seed, so every run sees the same numbers.
import { type APIRequestContext, expect, test, type Page } from "@playwright/test";

import { apiUrl, testKey } from "../playwright.config";

const HEADERS = { "x-api-key": testKey };
const truth = (c: number, t: number) => 2 + 1.5 * c + 0.05 * t;

/** Seeded standard-normal noise (mulberry32 + Box-Muller). A formula such as sin(i)
 * would not do: on evenly spaced inputs it is a smooth signal the model can learn. */
function noise(seed: number): () => number {
  let state = seed >>> 0;
  const uniform = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return () => Math.sqrt(-2 * Math.log(1 - uniform())) * Math.cos(2 * Math.PI * uniform());
}

/** 30 rows of stiffness = 2 + 1.5 c + 0.05 t plus noise of 0.5 kPa. */
function rows() {
  const normal = noise(20261203);
  return Array.from({ length: 30 }, (_, i) => {
    const c = 5 + ((i * 7) % 30) / 3;
    const t = 30 + ((i * 11) % 30) * 3;
    return { c, t, y: truth(c, t) + 0.5 * normal() };
  });
}

async function send(request: APIRequestContext, path: string, data: unknown) {
  const response = await request.post(`${apiUrl}/api/v1${path}`, { headers: HEADERS, data });
  expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
  return response.json();
}

const created: string[] = [];

async function newProject(request: APIRequestContext, name: string): Promise<string> {
  const id: string = (await send(request, "/projects", { name })).id;
  created.push(id);
  return id;
}

// The API process is shared with the other browser tests, which expect to start empty.
test.afterEach(async ({ request }) => {
  for (const id of created.splice(0)) {
    const gone = await request.delete(`${apiUrl}/api/v1/projects/${id}`, { headers: HEADERS });
    expect(gone.status(), await gone.text()).toBe(204);
  }
});

async function openExperiments(page: Page, project: string) {
  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(testKey);
  await page.getByRole("button", { name: "Open my projects" }).click();
  await expect(page.getByRole("link", { name: "What works" })).toBeVisible();
  await page.goto(`/projects/${project}`);
  await page.getByRole("tab", { name: "Datasets and predictions" }).click();
  await expect(page.getByRole("heading", { name: "Datasets", exact: true })).toBeVisible();
}

test("stores a dataset, freezes a prediction and compares a later measurement", async ({
  page, request,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await openExperiments(page, await newProject(request, "Browser datasets"));
  await expect(page.getByText("No dataset yet.", { exact: false })).toBeVisible();
  await expect(page.getByText("No stored prediction yet.")).toBeVisible();

  await page.getByText("Add a dataset", { exact: true }).click();
  await page.getByLabel("Dataset name").fill("Hydrogel stiffness (synthetic)");
  await page.getByLabel("Table").fill(
    ["concentration, time, stiffness", ...rows().map((r) => `${r.c}, ${r.t}, ${r.y}`)].join("\n"),
  );
  await page.getByLabel("Units").fill("percent, s, kPa");
  await page.getByLabel("Data source").selectOption("synthetic");
  await page.getByRole("button", { name: "Save dataset" }).click();

  const dataset = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Hydrogel stiffness (synthetic)" }),
  });
  await expect(dataset.getByText("Synthetic data", { exact: true })).toBeVisible();
  await expect(dataset.getByText("30 rows", { exact: false })).toBeVisible();

  await dataset.getByLabel(/Points to predict from/).fill("10, 60");
  await dataset.getByRole("button", { name: "Predict and store" }).click();
  await expect(dataset.getByRole("status")).toContainText("1 prediction(s) stored");

  const prediction = page.getByRole("listitem").filter({
    has: page.getByText("Prediction, not a measurement", { exact: true }),
  });
  await expect(prediction).toHaveCount(1);
  await expect(prediction.getByText("Inside the data", { exact: true })).toBeVisible();
  await expect(prediction.getByText(/95% interval/)).toBeVisible();

  await prediction.getByText("Measurements for this prediction", { exact: true }).click();
  await expect(prediction.getByText("No measurement recorded yet.")).toBeVisible();
  await prediction.getByLabel("Measured value").fill("20000");
  await prediction.getByLabel("Unit").fill("Pa");
  await prediction.getByRole("button", { name: "Record measurement" }).click();
  const measurements = prediction.getByRole("table");
  await expect(measurements.getByRole("cell", { name: "20", exact: true })).toBeVisible();
  await expect(measurements.getByRole("cell", { name: "browser-test" })).toBeVisible();
  await expect(page.getByText(/1 measurement\(s\) compared/)).toBeVisible();

  await prediction.getByLabel("Measured value").fill("3");
  await prediction.getByLabel("Unit").fill("s");
  await prediction.getByRole("button", { name: "Record measurement" }).click();
  await expect(prediction.getByRole("alert")).toContainText("The prediction is in");
  await expect(measurements.getByRole("row")).toHaveCount(2);

  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBe(true);
});

test("pages through predictions, changes the interval factor and rejects a worse update", async ({
  page, request,
}) => {
  const project = await newProject(request, "Browser model versions");
  const data = rows();
  const dataset = await send(request, `/projects/${project}/datasets`, {
    name: "Hydrogel stiffness (synthetic)", is_synthetic: true,
    inputs: [
      { name: "concentration", unit: "percent", values: data.map((r) => r.c) },
      { name: "time", unit: "s", values: data.map((r) => r.t) },
    ],
    output: { name: "stiffness", unit: "kPa", values: data.map((r) => r.y) },
  });
  // 24 predictions, each then measured. The measurements scatter more than the dataset
  // did (same pattern in both halves, so there is no drift), which makes the model's
  // own intervals too narrow.
  const points = Array.from({ length: 24 }, (_, i) => ({
    concentration: 6 + ((i * 5) % 24) / 3, time: 40 + ((i * 7) % 24) * 3,
  }));
  const run = await send(request, `/projects/${project}/datasets/${dataset.id}/predictions`, {
    query_points: points,
  });
  const scatter = [1.2, -0.9, 0.4, -1.3, 0.8, -0.3];
  for (const [i, stored] of run.predictions.entries()) {
    const point = points[i] as { concentration: number; time: number };
    await send(request, `/projects/${project}/predictions/${stored.id}/observations`, {
      value: truth(point.concentration, point.time) + (scatter[i % 6] as number), unit: "kPa",
    });
  }

  await openExperiments(page, project);
  const pager = page.getByRole("navigation", { name: "Pages of stored predictions" });
  const shown = page.getByText("Prediction, not a measurement", { exact: true });
  await expect(pager).toContainText("Predictions 1 to 20 of 24, newest first");
  await expect(shown).toHaveCount(20);
  await expect(pager.getByRole("button", { name: "Previous page" })).toBeDisabled();
  await pager.getByRole("button", { name: "Next page" }).click();
  await expect(pager).toContainText("Predictions 21 to 24 of 24, newest first");
  await expect(shown).toHaveCount(4);
  await expect(pager.getByRole("button", { name: "Next page" })).toBeDisabled();

  await page.getByText("Model data version", { exact: true }).click();
  const model = page.locator("details").filter({ hasText: "Model data version" });
  await expect(model.getByText("Version 1 is active")).toBeVisible();
  await expect(model.getByRole("heading", { name: "How version 1 is holding up" })).toBeVisible();
  await expect(model.getByText(/No drift detected in 24 observations/)).toBeVisible();

  // Interval factor: apply the estimate, then withdraw it.
  const reason = model.getByLabel("Reason for changing the interval factor");
  const apply = model.getByRole("button", { name: /^Use intervals .+ times as wide for new predictions$/ });
  await expect(apply).toBeDisabled();
  await reason.fill("Measurements scatter more than the dataset did.");
  await apply.click();
  await expect(model.getByText(/New predictions carry intervals .+ times/)).toBeVisible();
  await expect(apply).toHaveCount(0);
  await reason.fill("Back to the model's own intervals for this test.");
  await model.getByRole("button", { name: /^Go back to the model/ }).click();
  await expect(apply).toBeVisible();

  // These noisy measurements do not make a better model: the candidate is refused.
  await model.getByRole("button", { name: "Evaluate an update" }).click();
  const comparison = model.getByRole("table", { name: "Current model against the candidate" });
  await expect(comparison.getByRole("row")).toHaveCount(3, { timeout: 30_000 });
  await expect(model.getByText("Worse: cannot be approved")).toBeVisible();
  await model.getByLabel("Reason for your decision").fill("Scatter only; nothing to learn here.");
  await expect(model.getByRole("button", { name: "Approve as version 2" })).toBeDisabled();
  await model.getByRole("button", { name: "Reject" }).click();
  await expect(comparison).toHaveCount(0);
  await expect(model.getByText("Version 1 is active")).toBeVisible();
});

test("approves an update that the new measurements support, then switches back", async ({
  page, request,
}) => {
  // The dataset covers 5 to 9 percent, where stiffness is a straight line. Above 9 it
  // curves, so a model fitted to the dataset alone is wrong at 9.5 to 15 percent.
  const curved = (c: number) => 2 + 1.5 * c + 0.4 * Math.max(c - 9, 0) ** 2;
  const normal = noise(20261204);
  const low = Array.from({ length: 30 }, (_, i) => 5 + ((i * 7) % 30) * (4 / 29));
  const project = await newProject(request, "Browser model update");
  const dataset = await send(request, `/projects/${project}/datasets`, {
    name: "Stiffness, low concentrations (synthetic)", is_synthetic: true,
    inputs: [{ name: "concentration", unit: "percent", values: low }],
    output: { name: "stiffness", unit: "kPa", values: low.map((c) => curved(c) + 0.2 * normal()) },
  });
  const high = [10, 10.5, 11, 11.5, 12, 12.5, 13, 13.5, 14, 14.5, 15, 9.5];
  const run = await send(request, `/projects/${project}/datasets/${dataset.id}/predictions`, {
    query_points: high.map((concentration) => ({ concentration })),
  });
  for (const [i, stored] of run.predictions.entries()) {
    await send(request, `/projects/${project}/predictions/${stored.id}/observations`, {
      value: curved(high[i] as number) + 0.2 * normal(), unit: "kPa",
    });
  }

  await openExperiments(page, project);
  await page.getByText("Model data version", { exact: true }).click();
  const model = page.locator("details").filter({ hasText: "Model data version" });
  await expect(model.getByText("Version 1 is active")).toBeVisible();
  await model.getByRole("button", { name: "Evaluate an update" }).click();
  const comparison = model.getByRole("table", { name: "Current model against the candidate" });
  await expect(comparison.getByRole("row")).toHaveCount(3);
  await expect(model.getByText("Improvement supported on these points")).toBeVisible();
  await expect(model.getByText(/It has no effect until it is approved/)).toBeVisible();
  await expect(model.getByText("Version 1 is active")).toBeVisible();
  const approve = model.getByRole("button", { name: "Approve as version 2" });
  await expect(approve).toBeDisabled();
  await model.getByLabel("Reason for your decision").fill("Reviewed the 12 new measurements.");
  await approve.click();
  await expect(model.getByText("Version 2 is active")).toBeVisible();
  await expect(model.getByText(/42 rows/)).toBeVisible();
  await expect(comparison).toHaveCount(0);

  await model.getByLabel("Version", { exact: true }).fill("1");
  await model.getByLabel("Reason for switching").fill("Checking that a rollback works.");
  await model.getByRole("button", { name: "Make this version active" }).click();
  await expect(model.getByText("Version 1 is active")).toBeVisible();
  await expect(model.getByText(/30 rows/)).toBeVisible();
  await expect(model.getByRole("heading", { name: "Version history" })).toBeVisible();
});
test("stores a dataset whose rows belong to batches and predicts from it", async ({
  page, request,
}) => {
  await openExperiments(page, await newProject(request, "Browser batches"));
  await page.getByText("Add a dataset", { exact: true }).click();
  await page.getByLabel("Dataset name").fill("Batches (synthetic)");
  await page.getByLabel("Table").fill(
    ["concentration, time, stiffness", ...rows().map((r) => `${r.c}, ${r.t}, ${r.y}`)].join("\n"),
  );
  await page.getByLabel("Units").fill("percent, s, kPa");
  await page.getByLabel("How the rows are related").selectOption("groups");
  await page.getByLabel("Group of each row").fill(
    Array.from({ length: 30 }, (_, i) => `batch ${Math.floor(i / 3)}`).join("\n"),
  );
  await page.getByLabel("Data source").selectOption("synthetic");
  await page.getByRole("button", { name: "Save dataset" }).click();

  const dataset = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Batches (synthetic)" }),
  });
  await expect(dataset.getByText(/Rows belong to 10 groups: models are tested on whole/)).toBeVisible();
  await dataset.getByLabel(/Points to predict from/).fill("10, 60");
  await dataset.getByRole("button", { name: "Predict and store" }).click();
  await expect(dataset.getByRole("status")).toContainText("1 prediction(s) stored");
  await expect(page.getByText("Prediction, not a measurement", { exact: true })).toHaveCount(1);
});

test("pages datasets and names the source of a prediction when its dataset is off-page", async ({
  page, request,
}) => {
  const project = await newProject(request, "Browser dataset pages");
  const data = rows();
  let oldest = "";
  for (let index = 1; index <= 12; index++) {
    const dataset = await send(request, `/projects/${project}/datasets`, {
      name: `Synthetic material ${index}`, is_synthetic: true,
      inputs: [
        { name: "concentration", unit: "percent", values: data.map((row) => row.c) },
        { name: "time", unit: "s", values: data.map((row) => row.t) },
      ],
      output: { name: "stiffness", unit: "kPa", values: data.map((row) => row.y + index) },
    });
    if (index === 1) oldest = dataset.id;
  }
  await send(request, `/projects/${project}/datasets/${oldest}/predictions`, {
    query_points: [{ concentration: 10, time: 60 }],
  });

  await openExperiments(page, project);
  const datasets = page.getByRole("region", { name: "Datasets", exact: true });
  const pager = datasets.getByRole("navigation", { name: "Pages of datasets" });
  const source = datasets.getByRole("heading", { name: "Synthetic material 1", exact: true });
  await expect(pager).toContainText("Datasets 1 to 10, newest first");
  await expect(datasets.getByRole("listitem")).toHaveCount(10);
  await expect(source).toHaveCount(0);
  await expect(page.getByText(/dataset Synthetic material 1 · frozen/)).toBeVisible();

  await pager.getByRole("button", { name: "Next page" }).click();
  await expect(pager).toContainText("Datasets 11 to 12, newest first");
  await expect(source).toBeVisible();
  await expect(datasets.getByRole("listitem")).toHaveCount(2);
  await expect(pager.getByRole("button", { name: "Next page" })).toBeDisabled();
});
