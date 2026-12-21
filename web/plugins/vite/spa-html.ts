import type { IncomingHttpHeaders } from 'node:http'
import type { Plugin } from 'vite'
import { AsyncLocalStorage } from 'node:async_hooks'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { pathToFileURL } from 'node:url'
import { loadEnv } from 'vite'
import { buildServerBundle } from '../../scripts/build-server.ts'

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
      const loaded = loadEnv(mode, projectRoot, '')
      for (const [key, value] of Object.entries(loaded)) {
        if (process.env[key] === undefined) process.env[key] = value
      }
    },
    configureServer(server) {
      const configuredBasePath = (process.env.NEXT_PUBLIC_BASE_PATH || '').replace(/\/$/, '')

      server.middlewares.use((req, res, next) => {
        const rawUrl = req.url ?? '/'
        const queryIndex = rawUrl.indexOf('?')
        const pathname = queryIndex === -1 ? rawUrl : rawUrl.slice(0, queryIndex)
        const search = queryIndex === -1 ? '' : rawUrl.slice(queryIndex)
        const routePathname =
          configuredBasePath &&
          (pathname === configuredBasePath || pathname.startsWith(`${configuredBasePath}/`))
            ? pathname.slice(configuredBasePath.length) || '/'
            : pathname

        if (routePathname.length > 1 && routePathname.endsWith('/')) {
          const canonicalRoutePath = `/${routePathname.replace(/^\/+|\/+$/g, '')}`
          res.statusCode = 308
          res.setHeader('Location', `${configuredBasePath}${canonicalRoutePath}${search}`)
          res.end()
          return
        }

        if (routePathname === '/explore/apps') {
          res.statusCode = 308
          res.setHeader('Location', `${configuredBasePath || '/'}${search}`)
          res.end()
          return
        }

        const headers = toWebHeaders(req.headers)

        if (
          routePathname === '/auth/refresh' ||
          /^\/log-exports\/[^/]+\/(?:conversation|workflow|agent)\/[^/]+\/[^/]+\/?$/.test(
            routePathname,
          )
        ) {
          void (async () => {
            const mod = await server.ssrLoadModule('/server/routes.ts')
            const app = mod.createServerRoutesApp() as {
              fetch: (request: Request) => Promise<Response>
            }
            const host = req.headers.host ?? 'localhost:3000'
            const webReq = new Request(`http://${host}${rawUrl}`, {
              method: req.method ?? 'GET',
              headers,
            })
            const webRes = await app.fetch(webReq)
            res.statusCode = webRes.status
            webRes.headers.forEach((value, key) => {
              if (key.toLowerCase() === 'set-cookie') return
              res.setHeader(key, value)
            })
            const setCookies =
              typeof webRes.headers.getSetCookie === 'function' ? webRes.headers.getSetCookie() : []
            if (setCookies.length) res.setHeader('Set-Cookie', setCookies)
            if (webRes.body) {
              res.end(new Uint8Array(await webRes.arrayBuffer()))
            } else {
              res.end()
            }
          })().catch(next)
          return
        }

        devRequestHeadersStorage.run(headers, next)
      })
    },
    async configurePreviewServer(server) {
      if (process.env.VITE_PLATFORM === 'cloudflare') return

      const clientDistDir = path.resolve(server.config.root, server.config.build.outDir)
      const builtNodeAppPath = path.resolve(projectRoot, 'dist/server/node-app.mjs')
      if (!fs.existsSync(builtNodeAppPath)) {
        await buildServerBundle(projectRoot)
      }

      const [{ getRequestListener }, { createNodeWebApp }] = await Promise.all([
        import('@hono/node-server'),
        import(pathToFileURL(builtNodeAppPath).href) as Promise<
          typeof import('../../server/node-app.ts')
        >,
      ])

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
      return mod.injectSpaHtmlRuntime(html, {
        locale: mod.resolveRequestLocale(headers),
      })
    },
  }
}
