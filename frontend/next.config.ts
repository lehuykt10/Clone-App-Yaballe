import path from "node:path";
import type { NextConfig } from "next";

const config: NextConfig = {
  // The browser only talks to this origin, so the login cookie stays first-party and httpOnly.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.BACKEND_URL ?? "http://localhost:8000"}/api/:path*` }];
  },
  devIndicators: false,
  turbopack: { root: path.resolve(".") },
};

export default config;
