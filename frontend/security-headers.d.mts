export interface SecurityHeader {
  key: string;
  value: string;
}

export function buildSecurityHeaders(options?: { isDev?: boolean }): SecurityHeader[];
