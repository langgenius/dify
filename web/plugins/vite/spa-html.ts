import type { IncomingHttpHeaders } from 'node:http'
import type { Plugin } from 'vite'
import { AsyncLocalStorage } from 'node:async_hooks'
import { loadServerEnvFiles } from '../../server/load-env.ts'
import { stripBasePath } from '../../utils/url-path.ts'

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
      server.middlewares.use((req, _res, next) => {
        devRequestHeadersStorage.run(toWebHeaders(req.headers), next)
      })
    },
    async transformIndexHtml(html, ctx) {
      if (!ctx.server) return html
      const headers = devRequestHeadersStorage.getStore() ?? new Headers()
      const mod = (await ctx.server.ssrLoadModule(
        '/server/html.ts',
      )) as typeof import('../../server/html.ts')
      const { getStartupAttributes } = (await ctx.server.ssrLoadModule(
        '/server/startup-shell.ts',
      )) as typeof import('../../server/startup-shell.ts')
      const [pathname = '/'] = (ctx.originalUrl ?? '/').split('?')
      const basePath = ctx.server.config.base.replace(/\/$/, '')
      return mod.injectSpaHtmlRuntime(html, {
        locale: mod.resolveRequestLocale(headers),
        extraAttributes: getStartupAttributes(stripBasePath(pathname, basePath), headers),
      })
    },
  }
}
