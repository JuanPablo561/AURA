import type { Metadata } from "next";

import { PredictionPanel } from "@/components/PredictionPanel";

export const metadata: Metadata = { title: "Prediction · Scientific Intelligence System" };

export default function PredictionPage() {
  return (
    <div className="stack-lg">
      <header className="stack measure">
        <h1>Prediction</h1>
        <p>
          Fit regression models to a table of measurements, test the chosen one on rows it has
          not seen, and predict new points with an uncertainty interval.
        </p>
      </header>
      <PredictionPanel />
    </div>
  );
}
