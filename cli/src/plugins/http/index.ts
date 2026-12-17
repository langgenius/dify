import type { Dispatcher, FormData, RequestInit } from 'undici'
import type { ServerErrorBody } from '@/errors/base'
import type { ErrorCodeValue } from '@/errors/codes'
import type { CatalogService } from '@/plugins/catalog'
import { Agent, fetch, Headers } from 'undici'
import { BaseError, HttpClientError, LOGIN_REJECTED_HINT, unknownError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { errorMessage } from '@/errors/message'
import { definePlugin } from '@/kernel/plugin'
import { buildFetchInit } from '@/net/fetch-init'
import { proxyDispatcher } from '@/net/proxy'
import { catalog, CATALOG_HEADER, CATALOG_PATH, fingerprintOf } from '@/plugins/catalog'
import { config } from '@/plugins/config'
import { env } from '@/plugins/env'
import { session } from '@/plugins/session'
import { token } from '@/plugins/token'
import { parseHints } from '@/protocol/hint'
import { parseUnixServer } from '@/util/host'
import { userAgent } from '@/version/info'

export type HttpRequest = Readonly<{
  method: string
  path: string
  query?: Readonly<Record<string, string | readonly string[]>>
  json?: unknown
  form?: FormData
  headers?: Readonly<Record<string, string>>
  signal?: AbortSignal
  auth?: boolean
}>
export type RequestBuilder = (catalog: CatalogService) => HttpRequest | Promise<HttpRequest>
export type HttpService = {
  readonly request: (build: RequestBuilder) => Promise<Response>
  readonly fetchCatalog: () => Promise<Uint8Array>
}

const HttpStatus = {
  Unauthorized: 401,
  Forbidden: 403,
  TooManyRequests: 429,
  NotFound: 404,
  PreconditionFailed: 412,
} as const

const CATALOG_STALE_CODE = 'catalog_stale'
const CATALOG_UNAVAILABLE_PREFIX = 'failed to fetch the catalog: '
// `refresh cache` would only repeat the fetch that failed, so it is not suggested.
const CATALOG_UNAVAILABLE_HINT =
  'check that the saved server URL is right and the server is reachable, then retry'

// The catalog fetch is the CLI's first request, so its failure has to name itself:
// a rejected status for the catalog route, or whatever the network said.
function catalogFailure(cause: unknown): string {
  if (cause instanceof HttpClientError && cause.httpStatus !== undefined)
    return `HTTP ${cause.httpStatus} from ${CATALOG_PATH}`
  return errorMessage(cause)
}

const PERMISSION_DENIED_HINT = 'permission denied: this account may not do this'

// `hint` replaces the server's hint; `fallbackHint` only fills in when it sent none.
type StatusMapping = Readonly<{ code: ErrorCodeValue; hint?: string; fallbackHint?: string }>

const STATUS_MAPPINGS: Readonly<Record<number, StatusMapping>> = {
  [HttpStatus.Unauthorized]: { code: ErrorCode.AuthExpired, hint: LOGIN_REJECTED_HINT },
  // Logging in again does not grant a permission.
  [HttpStatus.Forbidden]: { code: ErrorCode.AccessDenied, fallbackHint: PERMISSION_DENIED_HINT },
  [HttpStatus.TooManyRequests]: { code: ErrorCode.RateLimited },
}

function classifyStatus(res: Response): StatusMapping {
  return STATUS_MAPPINGS[res.status] ?? { code: ErrorCode.ServerError }
}

function parseServerErrorBody(raw: string): ServerErrorBody | undefined {
  if (raw === '') return undefined
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return undefined
  }
  if (parsed === null || typeof parsed !== 'object') return undefined
  const record = parsed as Record<string, unknown>
  if (record.code !== undefined && typeof record.code !== 'string') return undefined
  const message = typeof record.message === 'string' ? record.message : record.error
  if (typeof message !== 'string') return undefined
  const body = { ...record, message } as ServerErrorBody
  return record.hints === undefined ? body : { ...body, hints: parseHints(record.hints) }
}

function appendQuery(url: URL, query: HttpRequest['query']): void {
  if (query === undefined) return
  for (const [key, value] of Object.entries(query)) {
    for (const v of Array.isArray(value) ? value : [value]) url.searchParams.append(key, v)
  }
}

function bodyAndContentType(req: HttpRequest): {
  body?: RequestInit['body']
  contentType?: string
} {
  if (req.form !== undefined) return { body: req.form }
  if (req.json !== undefined)
    return { body: JSON.stringify(req.json), contentType: 'application/json' }
  return {}
}

function isCatalogStale(err: unknown): err is HttpClientError {
  return (
    err instanceof HttpClientError &&
    err.httpStatus === HttpStatus.PreconditionFailed &&
    err.serverError?.code === CATALOG_STALE_CODE
  )
}

// A route the server dropped answers 404 before any catalog guard runs, so a 404 is
// the one rejection that can hide a stale catalog.
function isRouteMissing(err: unknown): err is HttpClientError {
  return err instanceof HttpClientError && err.httpStatus === HttpStatus.NotFound
}

// Resolves the request to send for a not-yet-loaded catalog: `build` runs once to see
// whether the caller needs auth at all (auth:false skips the catalog fetch entirely).
// A builder that resolves an op id against the empty catalog raises UnknownOp on that
// first run; that is expected here, so the catalog is fetched and `build` runs again.
async function resolveRequest(
  build: RequestBuilder,
  catalogService: CatalogService,
  fetchCatalog: () => Promise<Uint8Array>,
): Promise<HttpRequest> {
  if (catalogService.loaded) return build(catalogService)
  try {
    const first = await build(catalogService)
    if (first.auth === false) return first
  } catch (err) {
    if (!(err instanceof BaseError) || err.code !== ErrorCode.UnknownOp) throw err
  }
  await catalogService.replace(await fetchCatalog())
  return build(catalogService)
}

type ResolvedTarget = Readonly<{
  origin: string
  basePath: string
  socketPath?: string
  dispatcher?: Dispatcher
}>

function resolveServerTarget(server: string, insecure: boolean): ResolvedTarget {
  const unix = parseUnixServer(server)
  if (unix !== undefined) {
    // Unix-socket transport bypasses HTTP(S) proxies and targets http://localhost
    // so HTTP/1.1 requests carry a valid Host header over the local socket.
    return {
      origin: 'http://localhost',
      basePath: unix.basePath,
      socketPath: unix.socketPath,
      dispatcher: new Agent({ connect: { socketPath: unix.socketPath } }),
    }
  }
  const parsed = new URL(server)
  return {
    origin: parsed.origin,
    basePath: parsed.pathname.replace(/\/+$/, ''),
    dispatcher: insecure ? proxyDispatcher({ insecure: true }) : proxyDispatcher(),
  }
}

export const http = definePlugin({
  name: 'http',
  needs: [env, config, session, token, catalog],
  build: async (ctx): Promise<HttpService> => {
    const configService = await ctx.get(config)
    const sessionService = await ctx.get(session)
    const tokenService = await ctx.get(token)
    const catalogService = await ctx.get(catalog)

    const login = await sessionService.require()
    const { origin, basePath, socketPath, dispatcher } = resolveServerTarget(
      login.server,
      login.insecure,
    )
    if (dispatcher !== undefined) ctx.defer(() => dispatcher.close())

    async function send(req: HttpRequest): Promise<Response> {
      const url = new URL(`${basePath}${req.path}`, origin)
      appendQuery(url, req.query)

      const headers = new Headers(req.headers)
      headers.set('User-Agent', userAgent())
      headers.set('Accept', 'application/json')
      if (req.auth !== false) {
        headers.set('Authorization', `Bearer ${await tokenService.get()}`)
        headers.set(CATALOG_HEADER, catalogService.fingerprint)
      }
      const { body, contentType } = bodyAndContentType(req)
      if (contentType !== undefined) headers.set('Content-Type', contentType)

      // http.timeout is a deadline for the response headers, not for the whole
      // exchange: an SSE run streams for as long as the server keeps it open, so the
      // timer is cleared the moment `fetch` resolves and only `req.signal` still
      // governs the body read.
      const timeoutMs = (await configService.doc()).http.timeout
      const deadline = new AbortController()
      let deadlineExpired = false
      const timer = setTimeout(() => {
        deadlineExpired = true
        deadline.abort()
      }, timeoutMs)
      const signal = AbortSignal.any(
        req.signal === undefined ? [deadline.signal] : [deadline.signal, req.signal],
      )

      const init = buildFetchInit(
        { method: req.method, headers, body, signal },
        { insecure: login.insecure, dispatcher, unix: socketPath },
      )

      let res: Response
      try {
        res = await fetch(url, init)
      } catch (cause) {
        throw new BaseError({
          code: ErrorCode.NetworkConnection,
          message: deadlineExpired
            ? `${req.method} ${url.href} timed out after ${timeoutMs}ms`
            : `network error calling ${req.method} ${url.href}`,
          cause,
        })
      } finally {
        clearTimeout(timer)
      }
      if (res.ok) return res

      // The status still tells callers how to recover if the error body is unreadable.
      let rawResponse: string | undefined
      try {
        rawResponse = await res.text()
      } catch (cause) {
        if (signal.aborted) throw cause
      }
      const serverError = parseServerErrorBody(rawResponse ?? '')
      const { code, hint, fallbackHint } = classifyStatus(res)
      throw new HttpClientError({
        code,
        message: serverError?.message ?? `HTTP ${res.status}`,
        hint: hint ?? serverError?.hint ?? fallbackHint,
        httpStatus: res.status,
        method: req.method,
        url: url.toString(),
        rawResponse,
        serverError,
      })
    }

    const fetchCatalog: HttpService['fetchCatalog'] = async () => {
      try {
        const res = await send({ method: 'GET', path: CATALOG_PATH, auth: false })
        const bytes = new Uint8Array(await res.arrayBuffer())
        if (bytes.length === 0) throw unknownError('catalog response was empty')
        return bytes
      } catch (cause) {
        throw new BaseError({
          code: ErrorCode.CatalogUnavailable,
          message: `${CATALOG_UNAVAILABLE_PREFIX}${catalogFailure(cause)}`,
          hint: CATALOG_UNAVAILABLE_HINT,
          cause,
        })
      }
    }

    const catalogMoved = async (): Promise<boolean> => {
      let bytes: Uint8Array
      try {
        bytes = await fetchCatalog()
      } catch {
        return false
      }
      if (fingerprintOf(bytes) === catalogService.fingerprint) return false
      await catalogService.replace(bytes)
      return true
    }

    const request: HttpService['request'] = async (build) => {
      const req = await resolveRequest(build, catalogService, fetchCatalog)
      try {
        return await send(req)
      } catch (err) {
        if (isCatalogStale(err)) await catalogService.replace(await fetchCatalog())
        else if (!(isRouteMissing(err) && (await catalogMoved()))) throw err
        return await send(await build(catalogService))
      }
    }

    return { request, fetchCatalog }
  },
})
