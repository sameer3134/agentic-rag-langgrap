/** @type {import('next').NextConfig} */
const nextConfig = {
  // The browser only ever talks to this app's own /api routes (the BFF).
  // BACKEND_URL / BACKEND_API_KEY are read server-side in lib/server/backend.ts.
  reactStrictMode: true,
};

export default nextConfig;
