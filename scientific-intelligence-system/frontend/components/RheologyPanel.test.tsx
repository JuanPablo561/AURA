// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { RheologyPanel } from "./RheologyPanel";
import type { RheologyFitResponse } from "./RheologyResults";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: { post } }));
afterEach(cleanup);

it("rejects malformed measurement pairs and sends corrected stress data with their units", async () => {
  const response: RheologyFitResponse = {
    data_is_synthetic: false,
    notes: "Inert fluid reference sample",
    result: {
      description: { shear_rate_min: 1, shear_rate_max: 4, behaviour: "Approximately Newtonian" },
      fits: [],
      best_model: null,
      statistically_indistinguishable: [],
    },
  };
  post.mockResolvedValue(response);
  const user = userEvent.setup();
  render(<RheologyPanel />);
  await user.selectOptions(screen.getByLabelText("Second column"), "shear_stress");
  await user.selectOptions(screen.getByLabelText("Data source"), "measured");
  await user.type(screen.getByLabelText(/Source notes/), "Inert fluid reference sample");
  const unit = screen.getByLabelText("Shear stress unit");
  await user.clear(unit);
  await user.type(unit, "kPa");
  const measurements = screen.getByLabelText("Measurements");
  await user.type(measurements, "1,1e-3\n2,\n3,0.003\n4,0.004");
  const submit = screen.getByRole("button", { name: "Fit models" });
  await user.click(submit);

  expect(screen.getByRole("alert").textContent).toBe("Line 2 needs two positive finite numbers.");
  expect(post).not.toHaveBeenCalled();

  await user.clear(measurements);
  await user.paste("1,1e-3\n2\t2e-3\n3 0.003\n4,0.004");
  await user.click(submit);

  expect(post).toHaveBeenCalledExactlyOnceWith("/rheology/fit", {
    shear_rate: [1, 2, 3, 4],
    shear_rate_unit: "1/s",
    shear_stress: [0.001, 0.002, 0.003, 0.004],
    shear_stress_unit: "kPa",
    is_synthetic: false,
    notes: "Inert fluid reference sample",
  });
  expect(await screen.findByRole("heading", { name: "Model comparison" })).toBeTruthy();
  expect(screen.getByText("No candidate model could be fitted.")).toBeTruthy();
});
