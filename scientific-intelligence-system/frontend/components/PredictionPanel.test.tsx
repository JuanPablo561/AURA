// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { PredictionPanel, parseTable } from "./PredictionPanel";
import type { RegressionResponse } from "./PredictionResults";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: { post } }));
afterEach(cleanup);

const ROWS = Array.from({ length: 10 }, (_, index) => `${index + 1}, ${2 * index + 1}`).join("\n");

it("parses a table into named columns with units and query points", () => {
  const parsed = parseTable(`dose\tresponse\n${ROWS.replaceAll(", ", "\t")}`, "mg, kPa", "2.5\n40");
  expect(parsed.inputs).toEqual([
    { name: "dose", unit: "mg", values: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] },
  ]);
  expect(parsed.output.name).toBe("response");
  expect(parsed.output.unit).toBe("kPa");
  expect(parsed.output.values[9]).toBe(19);
  expect(parsed.query_points).toEqual([{ dose: 2.5 }, { dose: 40 }]);
});

it("explains what is wrong with a table before anything is sent", () => {
  expect(() => parseTable(`1, 2\n${ROWS}`, "mg, kPa", "")).toThrow("column names");
  expect(() => parseTable(`dose, response\n${ROWS}`, "mg", "")).toThrow("Enter 2 units");
  expect(() => parseTable("dose, response\n1, 2\n3, 4", "mg, kPa", "")).toThrow("at least ten");
  expect(() => parseTable(`dose, response\n${ROWS}\n11, x`, "mg, kPa", "")).toThrow("Data row 11");
  expect(() => parseTable(`dose, response\n${ROWS}`, "mg, kPa", "1, 2")).toThrow("Point 1");
});

it("sends the table with its declared source and shows predictions apart from measurements", async () => {
  const response: RegressionResponse = {
    data_is_synthetic: false,
    notes: "Bench notebook 12",
    result: {
      random_seed: 20261203,
      data: {
        n_rows: 10, n_train: 7, n_test: 3, content_sha256: "ab".repeat(32),
        output: { name: "response", unit: "kPa" },
      },
      candidates: [
        { model: "mean_baseline", evaluated: true, reason_not_evaluated: null, cv_folds: 7, cv_rmse: 5.1, cv_mae: 4.2 },
        { model: "quadratic", evaluated: false, reason_not_evaluated: "needs at least 6 rows", cv_folds: null, cv_rmse: null, cv_mae: null },
      ],
      selected_model: "linear",
      selection_note: "Simplest adequate candidate.",
      test_metrics: {
        n: 3, mae: 0.1, rmse: 0.12, r2: 0.99, interval_level: 0.95, interval_coverage: 1,
        baseline_rmse: 5, skill_vs_baseline: 0.97,
      },
      predictions: [{
        inputs: { dose: 40 }, value: 79.123456, unit: "kPa", interval_lower: 70, interval_upper: 88,
        interval_level: 0.95,
        uncertainty: [
          { kind: "aleatoric", method: "estimated_observation_noise", std: 0.5 },
          { kind: "epistemic", method: "ols:fitted_mean", std: 3.9 },
        ],
        extrapolation_risk: "extrapolation",
        domain_notes: ["dose=40 is outside the fitted range [1, 10]"],
      }],
      validity_domain: "dose in [1, 10] mg.",
      limitations: ["Computational result only."],
      warnings: ["At least one requested point is an extrapolation."],
    },
  };
  post.mockResolvedValue(response);
  const user = userEvent.setup();
  render(<PredictionPanel />);
  await user.click(screen.getByLabelText("Table"));
  await user.paste(`dose, response\n${ROWS}`);
  await user.type(screen.getByLabelText("Units"), "mg, kPa");
  await user.type(screen.getByLabelText(/Points to predict/), "40");
  await user.selectOptions(screen.getByLabelText("Data source"), "measured");
  await user.type(screen.getByLabelText(/Source notes/), "Bench notebook 12");
  await user.click(screen.getByRole("button", { name: "Evaluate and predict" }));

  expect(post).toHaveBeenCalledExactlyOnceWith("/predictive/regression", {
    inputs: [{ name: "dose", unit: "mg", values: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] }],
    output: { name: "response", unit: "kPa", values: [1, 3, 5, 7, 9, 11, 13, 15, 17, 19] },
    query_points: [{ dose: 40 }],
    is_synthetic: false,
    notes: "Bench notebook 12",
  });
  expect(await screen.findByRole("heading", { name: "Model evaluation and predictions" })).toBeTruthy();
  expect(screen.getByText("Experimental measurements", { selector: "strong" })).toBeTruthy();
  expect(screen.getByText("Prediction, not a measurement")).toBeTruthy();
  expect(screen.getByText("79.12")).toBeTruthy();
  expect(screen.getByText("70 to 88")).toBeTruthy();
  expect(screen.getByText("Extrapolation")).toBeTruthy();
  expect(screen.getByText("At least one requested point is an extrapolation.")).toBeTruthy();
  expect(screen.getByText("Not evaluated: needs at least 6 rows")).toBeTruthy();
});

it("sends group labels or the row order when the rows are not independent", async () => {
  post.mockReset();
  post.mockRejectedValue(new Error("stop here"));
  const user = userEvent.setup();
  render(<PredictionPanel />);
  await user.click(screen.getByLabelText("Table"));
  await user.paste(`dose, response\n${ROWS}`);
  await user.type(screen.getByLabelText("Units"), "mg, kPa");
  await user.selectOptions(screen.getByLabelText("Data source"), "synthetic");
  expect(screen.queryByLabelText("Group of each row")).toBeNull();

  await user.selectOptions(screen.getByLabelText("How the rows are related"), "groups");
  await user.click(screen.getByLabelText("Group of each row"));
  await user.paste("a\na\nb\nb\nc\nc\nd\nd\ne");
  await user.click(screen.getByRole("button", { name: "Evaluate and predict" }));
  expect(screen.getByRole("alert").textContent).toContain("10 rows and there are 9 groups");
  expect(post).not.toHaveBeenCalled();

  await user.click(screen.getByLabelText("Group of each row"));
  await user.paste("\ne");
  await user.click(screen.getByRole("button", { name: "Evaluate and predict" }));
  expect(post).toHaveBeenCalledExactlyOnceWith("/predictive/regression", expect.objectContaining({
    groups: ["a", "a", "b", "b", "c", "c", "d", "d", "e", "e"],
  }));
  expect(post.mock.calls[0]?.[1]).not.toHaveProperty("order");

  await user.selectOptions(screen.getByLabelText("How the rows are related"), "time");
  await user.click(screen.getByRole("button", { name: "Evaluate and predict" }));
  expect(post.mock.calls[1]?.[1]).toMatchObject({ order: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9] });
  expect(post.mock.calls[1]?.[1]).not.toHaveProperty("groups");
});
