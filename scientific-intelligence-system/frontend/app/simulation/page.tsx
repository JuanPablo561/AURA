import type { Metadata } from "next";

import { HeatDiffusionPanel } from "@/components/HeatDiffusionPanel";

export const metadata: Metadata = { title: "Heat diffusion · Scientific Intelligence System" };

export default function SimulationPage() {
  return (
    <div className="stack-lg">
      <header className="stack measure">
        <h1>Heat diffusion</h1>
        <p>Model how temperature evolves along a homogeneous, insulated slab of inert material.</p>
      </header>
      <HeatDiffusionPanel />
    </div>
  );
}
