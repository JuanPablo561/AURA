import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Component tests (*.test.tsx) opt into jsdom with a "@vitest-environment jsdom" comment:
// a simulated DOM, not a real browser.
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./", import.meta.url)) } },
});
