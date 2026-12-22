import type { IncomingHttpHeaders } from 'node:http'
import type { Plugin } from 'vite'
import { AsyncLocalStorage } from 'node:async_hooks'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { pathToFileURL } from 'node:url'
import { getRequestListener } from '@hono/node-server'
import { buildServerBundle } from '../../scripts/build-server.ts'
import { loadServerEnvFiles } from '../../server/load-env.ts'
import { stripBasePath } from '../../utils/url-path.ts'

/** URL namespaces that `server/routes.ts` owns; everything else is a client route. */
const SERVER_ROUTE_RE = /^\/(?:auth\/refresh$|log-exports\/)/

const devRequestHeadersStorage = new AsyncLocalStorage<Headers>()

function toWebHeaders(rawHeaders: IncomingHttpHeaders): Headers {
  const headers = new Headers()
  for (const [key, value] of Object.entries(rawHeaders)) {
    if (Array.isArray(value)) {
      for (const item of value) headers.append(key, item)
    } else if (typeof value === 'string') {
      headers.set(key, value)
    }
  }
  return headers
}

export function spaDevPlugin(projectRoot: string): Plugin {
  return {
    name: 'dify-spa-dev',
    apply: 'serve',
    config(_, { mode }) {
      loadServerEnvFiles({ envDir: projectRoot, nodeEnv: mode })
    },
    configureServer(server) {
      const configuredBasePath = (process.env.NEXT_PUBLIC_BASE_PATH || '').replace(/\/$/, '')

      server.middlewares.use((req, res, next) => {
        const [pathname = '/'] = (req.url ?? '/').split('?')

        if (SERVER_ROUTE_RE.test(stripBasePath(pathname, configuredBasePath))) {
          void (async () => {
            const { createServerRoutesApp } = (await server.ssrLoadModule(
              '/server/routes.ts',
            )) as typeof import('../../server/routes.ts')
            await getRequestListener(createServerRoutesApp().fetch)(req, res)
          })().catch(next)
          return
        }

        devRequestHeadersStorage.run(toWebHeaders(req.headers), next)
      })
    },
    async configurePreviewServer(server) {
      if (process.env.VITE_PLATFORM === 'cloudflare') return

      const clientDistDir = path.resolve(server.config.root, server.config.build.outDir)
      const builtNodeAppPath = path.resolve(projectRoot, 'dist/server/node-app.mjs')
      if (!fs.existsSync(builtNodeAppPath)) {
        await buildServerBundle(projectRoot)
      }

      const { createNodeWebApp } = (await import(
        pathToFileURL(builtNodeAppPath).href
      )) as typeof import('../../server/node-app.ts')

      const configuredBasePath = (process.env.NEXT_PUBLIC_BASE_PATH || '').replace(/\/$/, '')
      const app = createNodeWebApp({
        clientDistDir,
        basePath: configuredBasePath,
      })
      const listener = getRequestListener(app.fetch)
      server.middlewares.use((req, res) => {
        void listener(req, res)
      })
    },
    async transformIndexHtml(html, ctx) {
      if (!ctx.server) return html
      const headers = devRequestHeadersStorage.getStore() ?? new Headers()
      const mod = (await ctx.server.ssrLoadModule(
        '/server/html.ts',
      )) as typeof import('../../server/html.ts')
      const { resolveStartupShell } = (await ctx.server.ssrLoadModule(
        '/server/startup-shell.ts',
      )) as typeof import('../../server/startup-shell.ts')
      const [pathname = '/'] = (ctx.originalUrl ?? '/').split('?')
      const basePath = ctx.server.config.base.replace(/\/$/, '')
      return mod.injectSpaHtmlRuntime(html, {
        locale: mod.resolveRequestLocale(headers),
        extraAttributes: {
          'data-startup-shell': resolveStartupShell(stripBasePath(pathname, basePath), headers),
        },
      })
    },
  }
}
