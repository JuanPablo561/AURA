// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import {
  type Assessment, type Dataset, DATASETS_PER_PAGE, ExperimentsPanel, type ObservationView,
  type StoredPrediction,
} from "./ExperimentsPanel";

const { get, post, remove } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), remove: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: { get, post, delete: remove } }));

const DATASET: Dataset = {
  id: "d1", name: "Hydrogel batch A", n_rows: 16, is_synthetic: false,
  content_sha256: "ab".repeat(32),
  variables: [
    { name: "concentration", unit: "percent", role: "input" },
    { name: "time", unit: "s", role: "input" },
    { name: "stiffness", unit: "kPa", role: "output" },
  ],
};

const PREDICTION: StoredPrediction = {
  id: "p1", dataset_ids: ["d1"], model_id: "linear",
  inputs: { concentration: { value: 9, unit: "percent" }, time: { value: 60, unit: "s" } },
  output_variables: ["stiffness"],
  central: { stiffness: { value: 18.5432, unit: "kPa" } },
  uncertainty: { stiffness: [
    { interval_lower: null, interval_upper: null, interval_level: null },
    { interval_lower: 17.7, interval_upper: 19.4, interval_level: 0.95 },
  ] },
  extrapolation_risk: "in_domain",
  frozen_at: "2026-12-03T10:00:00Z", frozen_sha256: "cd".repeat(32),
};

const EMPTY: Assessment = {
  n_predictions: 1, n_compared: 0, n_retrospective_excluded: 0, n_tampered_excluded: 0,
  mae: null, rmse: null, bias: null, interval_coverage: null, nominal_coverage: null,
  recalibration_suggested: false, message: "No observation recorded yet.",
};

function serve(state: {
  datasets: Dataset[]; predictions: StoredPrediction[]; assessment: Assessment;
  observations: ObservationView[];
}) {
  get.mockImplementation((path: string) => {
    if (path.endsWith("/datasets")) return Promise.resolve(state.datasets);
    if (path.endsWith("/predictions")) return Promise.resolve(state.predictions);
    if (path.endsWith("/prediction-assessment")) return Promise.resolve(state.assessment);
    if (path.endsWith("/predictions/p1")) {
      return Promise.resolve({ intact: true, n_observations: state.observations.length,
        observations: state.observations });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => { get.mockReset(); post.mockReset(); remove.mockReset(); });
afterEach(cleanup);

it("stores a dataset with its declared source and then predicts from it", async () => {
  const state = { datasets: [] as Dataset[], predictions: [] as StoredPrediction[],
    assessment: EMPTY, observations: [] };
  serve(state);
  post.mockImplementation((path: string) => {
    if (path.endsWith("/datasets")) { state.datasets = [DATASET]; return Promise.resolve(DATASET); }
    state.predictions = [PREDICTION];
    return Promise.resolve({
      report: { selected_model: "linear", warnings: ["Only 4 held-out rows."],
        test_metrics: { n: 4, rmse: 0.26, baseline_rmse: 3.4 } },
      predictions: [PREDICTION],
    });
  });
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);
  expect(await screen.findByText(/No dataset yet/)).toBeTruthy();

  await user.click(screen.getByText("Add a dataset"));
  await user.type(screen.getByLabelText("Dataset name"), "Hydrogel batch A");
  await user.click(screen.getByLabelText("Table"));
  const rows = Array.from({ length: 10 }, (_, i) => `${i + 5}, ${30 + i}, ${10 + i}`).join("\n");
  await user.paste(`concentration, time, stiffness\n${rows}`);
  await user.type(screen.getByLabelText("Units"), "percent, s, kPa");
  await user.selectOptions(screen.getByLabelText("Data source"), "measured");
  await user.click(screen.getByRole("button", { name: "Save dataset" }));

  expect(post).toHaveBeenCalledWith("/projects/proj/datasets", expect.objectContaining({
    name: "Hydrogel batch A", is_synthetic: false,
    output: { name: "stiffness", unit: "kPa", values: [10, 11, 12, 13, 14, 15, 16, 17, 18, 19] },
  }));
  expect(await screen.findByRole("heading", { name: "Hydrogel batch A" })).toBeTruthy();
  expect(screen.getByText("Experimental measurements", { selector: ".tag" })).toBeTruthy();

  const points = screen.getByLabelText(/Points to predict from/);
  await user.type(points, "9");
  await user.click(screen.getByRole("button", { name: "Predict and store" }));
  expect(screen.getByRole("alert").textContent).toBe("Point 1 needs 2 finite numbers.");
  await user.clear(points);
  await user.type(points, "9, 60");
  await user.click(screen.getByRole("button", { name: "Predict and store" }));

  expect(post).toHaveBeenLastCalledWith("/projects/proj/datasets/d1/predictions", {
    query_points: [{ concentration: 9, time: 60 }],
  });
  expect(await screen.findByText(/1 prediction\(s\) stored/)).toBeTruthy();
  expect(screen.getByText("Only 4 held-out rows.")).toBeTruthy();
  expect(await screen.findByText("18.54 kPa")).toBeTruthy();
  expect(screen.getByText("Prediction, not a measurement")).toBeTruthy();
});

it("records a measurement against a frozen prediction and shows how it compared", async () => {
  const state = { datasets: [DATASET], predictions: [PREDICTION], assessment: EMPTY,
    observations: [] as ObservationView[] };
  serve(state);
  post.mockImplementation(() => {
    const view: ObservationView = {
      result: { id: "r1", observed_at: "2026-12-04T10:00:00Z", authorized_by: "bob" },
      comparison: { unit: "kPa", observed: 18.9, error: -0.3568, inside_interval: true,
        retrospective: false },
    };
    state.observations = [view];
    state.assessment = { ...EMPTY, n_compared: 1, mae: 0.3568, rmse: 0.3568, bias: -0.3568,
      interval_coverage: 1, nominal_coverage: 0.95, message: "1 observation(s): too few to test." };
    return Promise.resolve(view);
  });
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);

  expect(await screen.findByText("18.54 kPa")).toBeTruthy();
  expect(screen.getByText(/95% interval 17.7 to/)).toBeTruthy();
  await user.click(screen.getByText("Measurements for this prediction"));
  expect(await screen.findByText("No measurement recorded yet.")).toBeTruthy();
  await user.type(screen.getByLabelText("Measured value"), "18900");
  const unit = screen.getByLabelText("Unit");
  await user.clear(unit);
  await user.type(unit, "Pa");
  await user.click(screen.getByRole("button", { name: "Record measurement" }));

  expect(post).toHaveBeenCalledExactlyOnceWith("/projects/proj/predictions/p1/observations", {
    value: 18900, unit: "Pa",
  });
  const table = await screen.findByRole("table");
  expect(within(table).getByText("18.9")).toBeTruthy();
  expect(within(table).getByText("-0.3568")).toBeTruthy();
  expect(within(table).getByText("Yes")).toBeTruthy();
  expect(await screen.findByText(/1 measurement\(s\) compared/)).toBeTruthy();
  expect(screen.getByText(/100% inside their interval \(stated 95%\)/)).toBeTruthy();
});

it("explains why a dataset with stored predictions cannot be deleted", async () => {
  serve({ datasets: [DATASET], predictions: [PREDICTION], assessment: EMPTY, observations: [] });
  remove.mockRejectedValue(new Error("This dataset has stored predictions made from it and cannot be deleted."));
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);
  await user.click(await screen.findByRole("button", { name: "Delete dataset" }));
  expect(remove).toHaveBeenCalledExactlyOnceWith("/projects/proj/datasets/d1");
  expect((await screen.findByRole("alert")).textContent).toContain("cannot be deleted");
});

it("shows stored predictions one page at a time, newest first", async () => {
  const all = Array.from({ length: 45 }, (_, i) => ({
    ...PREDICTION, id: `p${i}`, central: { stiffness: { value: 100 + i, unit: "kPa" } },
  }));
  get.mockImplementation((path: string, query?: { limit: number; offset: number }) => {
    if (path.endsWith("/datasets")) return Promise.resolve([DATASET]);
    if (path.endsWith("/prediction-assessment")) return Promise.resolve({ ...EMPTY, n_predictions: 45 });
    return Promise.resolve(all.slice(query?.offset ?? 0, (query?.offset ?? 0) + (query?.limit ?? 0)));
  });
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);

  const pager = await screen.findByRole("navigation", { name: "Pages of stored predictions" });
  expect(get).toHaveBeenCalledWith("/projects/proj/predictions", {
    limit: 20, offset: 0, newest_first: true,
  });
  expect(within(pager).getByText("Predictions 1 to 20 of 45, newest first")).toBeTruthy();
  expect(screen.getAllByText("Prediction, not a measurement")).toHaveLength(20);
  const previous = within(pager).getByRole("button", { name: "Previous page" }) as HTMLButtonElement;
  const next = within(pager).getByRole("button", { name: "Next page" }) as HTMLButtonElement;
  expect(previous.disabled).toBe(true);

  await user.click(next);
  expect(await within(pager).findByText("Predictions 21 to 40 of 45, newest first")).toBeTruthy();
  await user.click(next);
  expect(await within(pager).findByText("Predictions 41 to 45 of 45, newest first")).toBeTruthy();
  expect(get).toHaveBeenLastCalledWith("/projects/proj/prediction-assessment");
  expect(screen.getAllByText("Prediction, not a measurement")).toHaveLength(5);
  expect(screen.getByText("144 kPa")).toBeTruthy();
  expect(next.disabled).toBe(true);
  await user.click(previous);
  expect(await within(pager).findByText("Predictions 21 to 40 of 45, newest first")).toBeTruthy();
});

it("pages datasets without reloading predictions and keeps off-page dataset names", async () => {
  const count = DATASETS_PER_PAGE + 2;
  let datasets = Array.from({ length: count }, (_, i) => ({
    ...DATASET, id: `d${i + 1}`, name: `Hydrogel material ${i + 1}`,
  }));
  const linked = datasets[count - 1] as Dataset;
  get.mockImplementation((path: string, query: { limit: number; offset: number }) => {
    if (path.endsWith("/datasets")) {
      return Promise.resolve(datasets.slice(query.offset, query.offset + query.limit));
    }
    if (path.endsWith(`/datasets/${linked.id}`)) return Promise.resolve({ dataset: linked, columns: {} });
    if (path.endsWith("/predictions")) return Promise.resolve([{ ...PREDICTION, dataset_ids: [linked.id] }]);
    if (path.endsWith("/prediction-assessment")) return Promise.resolve(EMPTY);
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
  remove.mockImplementation((path: string) => {
    datasets = datasets.filter((dataset) => !path.endsWith(`/datasets/${dataset.id}`));
    return Promise.resolve();
  });
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);
  expect(await screen.findByText(new RegExp(`dataset ${linked.name}`))).toBeTruthy();
  expect(get).toHaveBeenCalledWith(`/projects/proj/datasets/${linked.id}`, { include_columns: false });
  const pager = screen.getByRole("navigation", { name: "Pages of datasets" });
  expect(within(pager).getByText("Datasets 1 to 10, newest first")).toBeTruthy();
  expect(screen.queryByRole("heading", { name: linked.name })).toBeNull();

  await user.click(within(pager).getByRole("button", { name: "Next page" }));
  expect(await within(pager).findByText("Datasets 11 to 12, newest first")).toBeTruthy();
  expect(screen.getByRole("heading", { name: linked.name })).toBeTruthy();
  expect(get.mock.calls.filter(([path]) => path === "/projects/proj/predictions")).toHaveLength(1);
  expect((within(pager).getByRole("button", { name: "Next page" }) as HTMLButtonElement).disabled)
    .toBe(true);

  const remaining = datasets[DATASETS_PER_PAGE] as Dataset;
  const item = screen.getByRole("heading", { name: remaining.name }).closest("li") as HTMLElement;
  await user.click(within(item).getByRole("button", { name: "Delete dataset" }));
  expect(await within(pager).findByText("Datasets 11 to 11, newest first")).toBeTruthy();
  await user.click(within(pager).getByRole("button", { name: "Previous page" }));
  expect(await within(pager).findByText("Datasets 1 to 10, newest first")).toBeTruthy();
  expect(await screen.findByText(new RegExp(`dataset ${linked.name}`))).toBeTruthy();
});
it("stores how the rows of a dataset are related and says so afterwards", async () => {
  const state = { datasets: [] as Dataset[], predictions: [], assessment: EMPTY, observations: [] };
  serve(state);
  post.mockImplementation(() => {
    state.datasets = [{ ...DATASET, row_relation: "grouped", group_labels: ["a", "b", "c", "d", "e"] }];
    return Promise.resolve(state.datasets[0]);
  });
  const user = userEvent.setup();
  render(<ExperimentsPanel projectId="proj" />);
  await user.click(await screen.findByText("Add a dataset"));
  await user.type(screen.getByLabelText("Dataset name"), "Batches");
  await user.click(screen.getByLabelText("Table"));
  const rows = Array.from({ length: 10 }, (_, i) => `${i + 5}, ${30 + i}, ${10 + i}`).join("\n");
  await user.paste(`concentration, time, stiffness\n${rows}`);
  await user.type(screen.getByLabelText("Units"), "percent, s, kPa");
  await user.selectOptions(screen.getByLabelText("Data source"), "measured");
  await user.selectOptions(screen.getByLabelText("How the rows are related"), "groups");
  await user.click(screen.getByLabelText("Group of each row"));
  await user.paste("a\na\nb\nb\nc\nc\nd\nd\ne");
  await user.click(screen.getByRole("button", { name: "Save dataset" }));
  expect(screen.getByRole("alert").textContent).toContain("10 rows and there are 9 groups");
  expect(post).not.toHaveBeenCalled();

  await user.click(screen.getByLabelText("Group of each row"));
  await user.paste("\ne");
  await user.click(screen.getByRole("button", { name: "Save dataset" }));
  expect(post).toHaveBeenCalledExactlyOnceWith("/projects/proj/datasets", expect.objectContaining({
    groups: ["a", "a", "b", "b", "c", "c", "d", "d", "e", "e"],
  }));
  expect(await screen.findByText(/Rows belong to 5 groups: models are tested on whole/)).toBeTruthy();
});
