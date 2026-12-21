import { Hono } from 'hono'
import { GET as handleAuthRefresh } from '@/app/auth/refresh/route'
import { GET as handleLogExportDownload } from '@/app/log-exports/[workspaceId]/[kind]/[appId]/[taskId]/route'
import { env } from '@/env'

export function createServerRoutesApp(basePathOption?: string): Hono {
  const app = new Hono()
  const prefix = (basePathOption ?? env.NEXT_PUBLIC_BASE_PATH) || ''

  const prefixes = prefix ? [prefix, ''] : ['']

  for (const base of prefixes) {
    app.get(`${base}/auth/refresh`, (c) => handleAuthRefresh(c.req.raw))
    app.get(`${base}/log-exports/:workspaceId/:kind/:appId/:taskId`, (c) => {
      const { workspaceId, kind, appId, taskId } = c.req.param()
      return handleLogExportDownload(c.req.raw, {
        params: Promise.resolve({ workspaceId, kind, appId, taskId }),
      })
    })
  }

  return app
}
