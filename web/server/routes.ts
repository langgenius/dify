import type { MiddlewareHandler } from 'hono'
import { Hono } from 'hono'
import { GET as handleAuthRefresh } from '@/app/auth/refresh/route'
import { GET as handleLogExportDownload } from '@/app/log-exports/[workspaceId]/[kind]/[appId]/[taskId]/route'
import { env } from '@/env'

const passThrough: MiddlewareHandler = (_c, next) => next()

/** HTTP routes the server answers itself instead of serving the SPA document. */
export function createServerRoutesApp(
  basePath: string = env.NEXT_PUBLIC_BASE_PATH,
  middleware: MiddlewareHandler = passThrough,
): Hono {
  const app = new Hono()

  for (const base of basePath ? [basePath, ''] : ['']) {
    app.get(`${base}/auth/refresh`, middleware, (c) => handleAuthRefresh(c.req.raw))
    app.get(`${base}/log-exports/:workspaceId/:kind/:appId/:taskId`, middleware, (c) =>
      handleLogExportDownload(c.req.raw, { params: Promise.resolve(c.req.param()) }),
    )
  }

  return app
}
