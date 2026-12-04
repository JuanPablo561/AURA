// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import {
  HISTORY_PER_PAGE, type ModelState, type ModelUpdate, ModelUpdatesPanel, type Monitoring,
} from "./ModelUpdatesPanel";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: { get, post } }));

const BASE: ModelState = {
  active_version: 1, next_version: 2, is_owner: true, n_training_rows: 30,
  n_new_observations: 3, min_new_observations: 5, pending_update: null, updates: [], history: [],
};

const CANDIDATE: ModelUpdate = {
  id: "u1", status: "candidate", base_version: 1, new_result_ids: Array(12).fill("r"),
  n_rows_before: 30, n_rows_after: 42, proposed_by: "carol", model_version: null,
  decided_by: null, decision_reason: null,
  comparison: {
    n_held_out: 12, unit: "kPa", current_rmse: 5.4321, candidate_rmse: 0.3712,
    current_mae: 4.1, candidate_mae: 0.29, interval_level: 0.95,
    current_interval_coverage: 0.25, candidate_interval_coverage: 0.9167,
    retained_n: 30, retained_rmse_current: 0.19, retained_rmse_candidate: 0.21,
    verdict: "improvement_supported", message: "On 12 held-out observation(s) the errors are smaller.",
  },
};

const QUIET: Monitoring = {
  drift: { n: 3, assessed: false, drift_suspected: false, message: "3 usable observation(s); at least 12 are needed." },
  calibration: { assessed: false, factor: null, observed_coverage: null, interval_level: null,
    message: "No usable observation yet." },
  applied_factor: 1, calibration_history: [],
};

const REASON = "Reviewed the twelve new runs.";
let state: ModelState;
let monitoring: Monitoring;

beforeEach(() => {
  get.mockReset(); post.mockReset();
  state = BASE;
  monitoring = QUIET;
  get.mockImplementation((path: string) =>
    Promise.resolve(path.endsWith("/monitoring") ? monitoring : state));
});
afterEach(cleanup);

async function open() {
  const user = userEvent.setup();
  render(<ModelUpdatesPanel projectId="proj" datasetId="d1" />);
  await user.click(screen.getByText("Model data version"));
  return user;
}

it("says which version is active and why an update cannot be evaluated yet", async () => {
  await open();
  expect(await screen.findByText("Version 1 is active")).toBeTruthy();
  expect(get).toHaveBeenCalledWith("/projects/proj/datasets/d1/model", {
    updates_limit: HISTORY_PER_PAGE + 1, updates_offset: 0,
    history_limit: HISTORY_PER_PAGE + 1, history_offset: 0,
  });
  expect(screen.getByText(/3 usable measurement\(s\).*2 more needed/)).toBeTruthy();
  expect((screen.getByRole("button", { name: "Evaluate an update" }) as HTMLButtonElement).disabled)
    .toBe(true);
  expect(screen.queryByText("Switch to another version")).toBeNull();
});

it("evaluates a candidate, shows both models and approves only with a reason", async () => {
  state = { ...BASE, n_new_observations: 12 };
  post.mockImplementation((path: string) => {
    if (path.endsWith("/model-updates")) {
      state = { ...state, pending_update: CANDIDATE, updates: [CANDIDATE] };
    } else {
      state = {
        ...state, active_version: 2, next_version: 3, pending_update: null,
        n_training_rows: 42, n_new_observations: 0,
        updates: [{ ...CANDIDATE, status: "approved", model_version: 2 }],
        history: [{ id: "a1", model_version: 2, kind: "approval", activated_by: "bob",
          reason: REASON, created_at: "2026-12-03T10:00:00Z" }],
      };
    }
    return Promise.resolve({});
  });
  const user = await open();
  await user.click(await screen.findByRole("button", { name: "Evaluate an update" }));
  expect(post).toHaveBeenCalledWith("/projects/proj/datasets/d1/model-updates", {});

  const table = await screen.findByRole("table", { name: "Current model against the candidate" });
  const [current, candidate] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
  expect(within(current as HTMLElement).getByText("5.432")).toBeTruthy();
  expect(within(current as HTMLElement).getByText("25%")).toBeTruthy();
  expect(within(candidate as HTMLElement).getByText("0.3712")).toBeTruthy();
  expect(within(candidate as HTMLElement).getByText("92%")).toBeTruthy();
  expect(screen.getByText("Improvement supported on these points")).toBeTruthy();
  expect(screen.getByText(/It has no effect until it is approved/)).toBeTruthy();
  expect(screen.getByText("Version 1 is active")).toBeTruthy();

  const approve = screen.getByRole("button", { name: "Approve as version 2" }) as HTMLButtonElement;
  expect(approve.disabled).toBe(true);
  await user.type(screen.getByLabelText("Reason for your decision"), REASON);
  await user.click(approve);
  expect(post).toHaveBeenLastCalledWith("/projects/proj/model-updates/u1/decision", {
    approve: true, reason: REASON,
  });
  expect(await screen.findByText("Version 2 is active")).toBeTruthy();
  expect(screen.getByText(/Approved version 2 by bob/)).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
});

it("does not offer approval of a worse candidate, but lets it be rejected", async () => {
  const guarded = {
    ...CANDIDATE, comparison: {
      ...CANDIDATE.comparison, retained_rmse_candidate: 0.6, verdict: "candidate_worse" as const,
      message: "The candidate fits the retained training rows more than 2 times worse.",
    },
  };
  state = {
    ...BASE, pending_update: guarded, updates: [guarded],
  };
  post.mockResolvedValue({});
  const user = await open();
  expect(await screen.findByText("Worse: cannot be approved")).toBeTruthy();
  expect(screen.getByText(guarded.comparison.message)).toBeTruthy();
  expect(screen.getByRole("columnheader", { name: /retained training rows/ })).toBeTruthy();
  await user.type(screen.getByLabelText("Reason for your decision"), REASON);
  expect((screen.getByRole("button", { name: "Approve as version 2" }) as HTMLButtonElement).disabled)
    .toBe(true);
  await user.click(screen.getByRole("button", { name: "Reject" }));
  expect(post).toHaveBeenCalledExactlyOnceWith("/projects/proj/model-updates/u1/decision", {
    approve: false, reason: REASON,
  });
});

it("switches back to an earlier version with a reason and shows a refusal", async () => {
  state = {
    ...BASE, active_version: 2, next_version: 3, n_training_rows: 42,
    updates: [{ ...CANDIDATE, status: "approved", model_version: 2 }],
    history: [{ id: "a1", model_version: 2, kind: "approval", activated_by: "bob",
      reason: REASON, created_at: "2026-12-03T10:00:00Z" }],
  };
  post.mockRejectedValue(new Error("Only the project owner can decide this."));
  const user = await open();
  await user.type(await screen.findByLabelText("Version"), "1");
  await user.type(screen.getByLabelText("Reason for switching"), "Two runs used the wrong batch.");
  await user.click(screen.getByRole("button", { name: "Make this version active" }));
  expect(post).toHaveBeenCalledExactlyOnceWith("/projects/proj/datasets/d1/model-rollback", {
    to_version: 1, reason: "Two runs used the wrong batch.",
  });
  expect((await screen.findByRole("alert")).textContent).toContain("Only the project owner");
});

it("warns about drift and reports interval coverage without changing anything", async () => {
  monitoring = {
    drift: { n: 24, assessed: true, drift_suspected: true,
      message: "Drift suspected: errors grow over time." },
    calibration: { assessed: false, factor: null, observed_coverage: 0.625, interval_level: 0.95,
      message: "Not computed: drift is suspected." },
    applied_factor: 1, calibration_history: [],
  };
  await open();
  expect(await screen.findByText("How version 1 is holding up")).toBeTruthy();
  expect(get).toHaveBeenCalledWith("/projects/proj/datasets/d1/monitoring", {
    limit: HISTORY_PER_PAGE + 1, offset: 0,
  });
  const drift = screen.getByText(/Drift suspected: errors grow over time/);
  expect(drift.className).toContain("caution");
  expect(screen.getByText(/63% of\s+measurements fell inside their\s+95% interval/)).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
});

it("applies the estimated interval factor with a reason, then withdraws it", async () => {
  const estimate = { assessed: true, factor: 1.8342, observed_coverage: 0.7, interval_level: 0.95,
    message: "On these 24 observations the intervals are too narrow." };
  monitoring = { ...QUIET, calibration: estimate };
  post.mockImplementation((path: string) => {
    monitoring = { ...monitoring, applied_factor: path.endsWith("/withdraw") ? 1 : 1.8342 };
    return Promise.resolve({});
  });
  const user = await open();
  const apply = await screen.findByRole("button", {
    name: "Use intervals 1.834 times as wide for new predictions",
  }) as HTMLButtonElement;
  expect(apply.disabled).toBe(true);
  expect(screen.queryByRole("button", { name: /Go back to the model/ })).toBeNull();
  await user.type(screen.getByLabelText("Reason for changing the interval factor"),
    "Too narrow on 24 runs.");
  await user.click(apply);
  expect(post).toHaveBeenCalledExactlyOnceWith("/projects/proj/datasets/d1/interval-calibration", {
    expected_factor: 1.8342, reason: "Too narrow on 24 runs.",
  });

  expect(await screen.findByText(/New predictions carry intervals 1.834 times/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Use intervals/ })).toBeNull();
  await user.type(screen.getByLabelText("Reason for changing the interval factor"),
    "Instrument noise fixed.");
  await user.click(screen.getByRole("button", { name: /Go back to the model/ }));
  expect(post).toHaveBeenLastCalledWith("/projects/proj/datasets/d1/interval-calibration/withdraw", {
    reason: "Instrument noise fixed.",
  });
  expect(await screen.findByRole("button", { name: /Use intervals 1.834 times/ })).toBeTruthy();
});

it("pages through the three histories independently and keeps decisions available", async () => {
  const count = HISTORY_PER_PAGE + 2;
  const changedAt = "2026-12-03T10:00:00Z";
  const updates: ModelUpdate[] = Array.from({ length: count }, (_, i) => ({
    ...CANDIDATE, id: `update-${i}`, status: "rejected", decided_by: "bob",
    decision_reason: `Update reason ${i}.`,
  }));
  const history: ModelState["history"] = Array.from({ length: count }, (_, i) => ({
    id: `version-${i}`, model_version: i + 2, kind: "approval", activated_by: "bob",
    reason: `Version reason ${i}.`, created_at: changedAt,
  }));
  const calibration: Monitoring["calibration_history"] = Array.from({ length: count }, (_, i) => ({
    id: `calibration-${i}`, kind: "apply", model_version: 2, factor: 2, decided_by: "bob",
    reason: `Calibration reason ${i}.`, created_at: changedAt,
  }));
  const limit = HISTORY_PER_PAGE + 1;
  get.mockImplementation((path: string, query: Record<string, number>) => {
    if (path.endsWith("/monitoring")) {
      const offset = query.offset ?? 0;
      return Promise.resolve({ ...QUIET, calibration_history: calibration.slice(offset, offset + limit) });
    }
    const updatesAt = query.updates_offset ?? 0;
    const historyAt = query.history_offset ?? 0;
    return Promise.resolve({
      ...BASE, active_version: 2, next_version: count + 2, pending_update: CANDIDATE,
      updates: updates.slice(updatesAt, updatesAt + limit),
      history: history.slice(historyAt, historyAt + limit),
    });
  });

  const user = await open();
  const updatePager = await screen.findByRole("navigation", { name: "Pages of model updates" });
  const versionPager = screen.getByRole("navigation", { name: "Pages of model versions" });
  const calibrationPager = screen.getByRole("navigation", { name: "Pages of interval calibrations" });
  const approve = screen.getByRole("button", { name: `Approve as version ${count + 2}` });
  expect(within(updatePager).getByText("Updates 1 to 10, oldest first")).toBeTruthy();
  expect(screen.getByText(/Update reason 0\./)).toBeTruthy();
  await user.type(screen.getByLabelText("Reason for your decision"), REASON);

  await user.click(within(updatePager).getByRole("button", { name: "Next page" }));
  expect(await screen.findByText(/Update reason 10\./)).toBeTruthy();
  expect(screen.queryByText(/Update reason 0\./)).toBeNull();
  expect(screen.getByText(/Version reason 0\./)).toBeTruthy();
  await waitFor(() => expect((approve as HTMLButtonElement).disabled).toBe(false));

  await user.click(within(versionPager).getByRole("button", { name: "Next page" }));
  expect(await screen.findByText(/Version reason 10\./)).toBeTruthy();
  expect(screen.getByText(/Update reason 10\./)).toBeTruthy();
  expect(get).toHaveBeenLastCalledWith("/projects/proj/datasets/d1/model", {
    updates_limit: limit, updates_offset: HISTORY_PER_PAGE,
    history_limit: limit, history_offset: HISTORY_PER_PAGE,
  });

  await user.click(within(calibrationPager).getByRole("button", { name: "Next page" }));
  expect(await screen.findByText(/Calibration reason 10\./)).toBeTruthy();
  expect(get).toHaveBeenLastCalledWith("/projects/proj/datasets/d1/monitoring", {
    limit, offset: HISTORY_PER_PAGE,
  });
  expect(screen.getByText(/Version reason 10\./)).toBeTruthy();
  expect((within(calibrationPager).getByRole("button", { name: "Next page" }) as HTMLButtonElement).disabled)
    .toBe(true);
});

it("shows a member the candidate and histories without owner controls", async () => {
  state = { ...BASE, is_owner: false, active_version: 2, next_version: 3, pending_update: CANDIDATE };
  monitoring = { ...QUIET, applied_factor: 1.2 };
  await open();
  expect(await screen.findByRole("table", { name: "Current model against the candidate" })).toBeTruthy();
  expect(screen.getByText("The project owner reviews and decides on this candidate.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Approve|Reject|Make this version active|Go back to the model/ }))
    .toBeNull();
});
