/**
 * Canonical paths for HTTP endpoints handled directly by the web server instead of the SPA
 * document. Kept in a zero-dependency module so both the Hono router and the build-time route
 * manifest share a single source of truth without regex parsing.
 */
export const SERVER_ROUTE_PATHS = {
  authRefresh: '/auth/refresh',
  logExportDownload: '/log-exports/:workspaceId/:kind/:appId/:taskId',
} as const
