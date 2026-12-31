import type { IncomingHttpHeaders, ServerResponse } from 'node:http'
import type { AddressInfo } from 'node:net'
import { createServer } from 'node:http'

export type Route = (res: ServerResponse) => void

export type ReleaseHost = Readonly<{
  url: string
  routes: Map<string, Route>
  seen: IncomingHttpHeaders[]
  stop: () => Promise<void>
}>

export function text(body: string, status = 200): Route {
  return (res) => {
    res.writeHead(status, { 'content-type': 'text/plain' })
    res.end(body)
  }
}

export function redirect(location: string): Route {
  return (res) => {
    res.writeHead(302, { location })
    res.end()
  }
}

const NOT_FOUND = text('not found', 404)

/** A loopback stand-in for the release host: each path answers from `routes`, else 404. */
export async function startReleaseHost(): Promise<ReleaseHost> {
  const routes = new Map<string, Route>()
  const seen: IncomingHttpHeaders[] = []
  const server = createServer((req, res) => {
    seen.push(req.headers)
    ;(routes.get(req.url ?? '') ?? NOT_FOUND)(res)
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  return {
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    routes,
    seen,
    stop: async () => {
      server.closeAllConnections()
      await new Promise((resolve) => server.close(resolve))
    },
  }
}
