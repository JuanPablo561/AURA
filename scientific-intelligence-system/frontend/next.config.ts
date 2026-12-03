import type { NextConfig } from "next";

// The browser never talks to the API directly: requests to /sis/* are proxied to the
// backend, so no CORS configuration is needed and the backend can stay on loopback.
const backend = process.env.SIS_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  async rewrites() {
    return [{ source: "/sis/:path*", destination: `${backend}/:path*` }];
  },
  // The literature flow is one synchronous request that can take over a minute.
  experimental: { proxyTimeout: 300_000 },
};

export default config;
