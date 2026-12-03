import type { Metadata } from "next";

import { RheologyPanel } from "@/components/RheologyPanel";

export const metadata: Metadata = { title: "Rheology · Scientific Intelligence System" };

export default function RheologyPage() {
  return (
    <div className="stack-lg">
      <header className="stack measure">
        <h1>Rheology</h1>
        <p>Compare six steady-shear models against a flow curve for an inert material.</p>
      </header>
      <RheologyPanel />
    </div>
  );
}
