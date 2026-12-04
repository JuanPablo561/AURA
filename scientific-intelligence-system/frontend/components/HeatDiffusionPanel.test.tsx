// @vitest-environment jsdom
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { HeatDiffusionPanel } from "./HeatDiffusionPanel";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: { post } }));

beforeEach(() => { post.mockReset(); });
afterEach(cleanup);

const RESULT = {
  method: "cell-centred finite volumes with cosine modes",
  equation: "dT/dt = alpha * d²T/dx²",
  boundary_condition: "insulated",
  diffusivity_m2_s: 1.2e-7,
  cell_width_m: 0.0025,
  cell_centres_m: [0.00125, 0.00375, 0.00625, 0.00875],
  times_s: [0, 6, 12, 18, 24, 30, 36, 42, 48, 54, 60],
  temperature_k: Array.from({ length: 11 }, (_, index) => (
    [310 - index * 0.5, 315 - index * 0.5, 300 + index * 0.5, 295 + index * 0.5]
  )),
  conservation_check: { quantity: "thermal energy", relative_error: 0, tolerance: 1e-12, passed: true },
  software_versions: { sis: "0.1.0" },
  physically_validated: false,
  limitations: ["No comparison with experimental measurements."],
};

it("submits the synthetic example and compares the initial and selected snapshots", async () => {
  const user = userEvent.setup();
  post.mockResolvedValue(RESULT);
  render(<HeatDiffusionPanel />);

  await user.click(screen.getByRole("button", { name: "Load synthetic example" }));
  await user.click(screen.getByRole("button", { name: "Run simulation" }));

  expect(post).toHaveBeenCalledExactlyOnceWith("/simulations/heat-diffusion", {
    length: { value: 10, unit: "mm" },
    diffusivity: { value: 0.12, unit: "mm^2/s" },
    duration: { value: 60, unit: "s" },
    initial_temperature: [310, 315, 300, 295],
    temperature_unit: "K",
    snapshots: 11,
  });
  expect(screen.getByText("Conservation check passed")).toBeDefined();
  expect(screen.getByText(/Physical validation pending/)).toBeDefined();

  const table = within(screen.getByRole("table", { name: "Initial and selected temperatures by cell" }));
  expect(table.getByRole("columnheader", { name: "At 60 s (K)" })).toBeDefined();
  const firstRow = within(table.getByRole("row", { name: "0.00125 310 305" }));
  expect(firstRow.getByRole("cell", { name: "305" })).toBeDefined();

  await user.selectOptions(screen.getByLabelText("Comparison time"), "5");
  expect(table.getByRole("columnheader", { name: "At 30 s (K)" })).toBeDefined();
  expect(firstRow.getByRole("cell", { name: "307.5" })).toBeDefined();
  await user.click(screen.getByText("Model assumptions and limitations"));
  expect(screen.getByText("No comparison with experimental measurements.")).toBeDefined();
});

it("rejects a malformed temperature profile before calling the API", async () => {
  const user = userEvent.setup();
  render(<HeatDiffusionPanel />);
  await user.click(screen.getByRole("button", { name: "Load synthetic example" }));
  const profile = screen.getByLabelText("Initial temperatures");
  await user.clear(profile);
  await user.type(profile, "310, 315, text, 295");
  await user.click(screen.getByRole("button", { name: "Run simulation" }));

  expect(screen.getByRole("alert").textContent).toContain("Enter finite temperatures");
  expect(post).not.toHaveBeenCalled();
});

it("prevents another submission while calculating and shows the API error", async () => {
  const user = userEvent.setup();
  const request = Promise.withResolvers<typeof RESULT>();
  post.mockReturnValue(request.promise);
  render(<HeatDiffusionPanel />);
  await user.click(screen.getByRole("button", { name: "Load synthetic example" }));
  await user.click(screen.getByRole("button", { name: "Run simulation" }));

  const submit = screen.getByRole("button", { name: "Simulating…" });
  expect(submit.closest("fieldset")?.disabled).toBe(true);
  expect(screen.getByRole("status").textContent).toContain("Calculating temperature profiles");
  await act(async () => { request.reject(new Error("The thermal diffusivity is out of range.")); });
  expect(screen.getByRole("alert").textContent).toBe("The thermal diffusivity is out of range.");
  expect(screen.queryByRole("table")).toBeNull();
});
