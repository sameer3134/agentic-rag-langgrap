/**
 * Security headers applied to every response (see next.config.mjs).
 *
 * script-src needs 'unsafe-inline' because Next.js emits inline bootstrap
 * scripts and this app doesn't use per-request nonces; dev additionally needs
 * 'unsafe-eval' for React Fast Refresh. connect-src is 'self': the browser may
 * only talk to this origin (the BFF), never to the backend directly.
 */
export function buildSecurityHeaders({ isDev = false } = {}) {
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  return [
    { key: "Content-Security-Policy", value: csp },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
    { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
  ];
}
