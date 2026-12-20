import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildSecurityHeaders } from "./security-headers.mjs";

const isDev = process.env.NODE_ENV !== "production";

/** @type {import('next').NextConfig} */
const nextConfig = {
  // The browser only ever talks to this app's own /api routes (the BFF).
  // Backend config is read server-side in lib/server/env.ts.
  reactStrictMode: true,
  poweredByHeader: false,
  // Self-contained server bundle for the Docker image.
  output: "standalone",
  // Monorepo: trace dependencies from the workspace root.
  outputFileTracingRoot: path.join(path.dirname(fileURLToPath(import.meta.url)), ".."),
  async headers() {
    return [{ source: "/:path*", headers: buildSecurityHeaders({ isDev }) }];
  },
};

export default nextConfig;
