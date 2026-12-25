import type { MiddlewareHandler } from 'hono'
import { Hono } from 'hono'
import { env } from '@/env'
import { handleAuthRefresh } from './handlers/auth-refresh'
import { handleLogExportDownload } from './handlers/log-export-download'
import { SERVER_ROUTE_PATHS } from './route-segments'

const passThrough: MiddlewareHandler = (_c, next) => next()

/** HTTP routes the server answers itself instead of serving the SPA document. */
export function createServerRoutesApp(
  basePath: string = env.NEXT_PUBLIC_BASE_PATH,
  middleware: MiddlewareHandler = passThrough,
): Hono {
  const app = new Hono()

  for (const base of basePath ? [basePath, ''] : ['']) {
    app.get(`${base}${SERVER_ROUTE_PATHS.authRefresh}`, middleware, (c) =>
      handleAuthRefresh(c.req.raw),
    )
    app.get(`${base}${SERVER_ROUTE_PATHS.logExportDownload}`, middleware, (c) =>
      handleLogExportDownload(c.req.raw, c.req.param()),
    )
  }

  return app
}
