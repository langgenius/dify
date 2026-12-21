import type { Plugin } from 'vite'
import { loadEnv } from 'vite'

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
        const pathname = rawUrl.split('?')[0] ?? '/'
        const routePathname =
          configuredBasePath &&
          (pathname === configuredBasePath || pathname.startsWith(`${configuredBasePath}/`))
            ? pathname.slice(configuredBasePath.length) || '/'
            : pathname

        if (routePathname === '/explore/apps') {
          res.statusCode = 308
          res.setHeader('Location', configuredBasePath || '/')
          res.end()
          return
        }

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
            const headers = new Headers()
            for (const [key, value] of Object.entries(req.headers)) {
              if (Array.isArray(value)) {
                for (const item of value) headers.append(key, item)
              } else if (value !== undefined) {
                headers.set(key, value)
              }
            }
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

        next()
      })
    },
    async transformIndexHtml(html, ctx) {
      if (!ctx.server) return html
      const headers = new Headers()
      const mod = (await ctx.server.ssrLoadModule(
        '/server/html.ts',
      )) as typeof import('../../server/html.ts')
      return mod.injectSpaHtmlRuntime(html, {
        locale: mod.resolveRequestLocale(headers),
      })
    },
  }
}
