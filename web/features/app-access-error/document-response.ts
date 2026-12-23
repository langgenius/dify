import { Buffer } from 'node:buffer'
import { timingSafeEqual } from 'node:crypto'
import { isIP } from 'node:net'
import { env } from '@/env'
import { isAccessMode } from '@/models/access-control'
import { parseWebAppAddress } from '@/service/webapp-address'
import { getRouterPathname } from '@/utils/url-path'
import { APP_UNAVAILABLE_PATH } from './document-constants'

const PROXY_SECRET_HEADER = 'x-dify-webapp-proxy-secret'
const VERIFIED_IP_HEADER = 'x-dify-webapp-client-ip'
const MAX_PREFLIGHT_BYTES = 8192

type WebAppDocumentRejection = {
  status: 403 | 404 | 503
  /** The visitor IP attested by the ingress, shown on the not-found page. */
  clientIp?: string
}

function authenticatedProxyIp(request: Request) {
  const expected = env.WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET
  const supplied = request.headers.get(PROXY_SECRET_HEADER)
  const ip = request.headers.get(VERIFIED_IP_HEADER)
  if (!expected || !supplied || !ip || !isIP(ip)) return undefined
  const expectedBytes = Buffer.from(expected)
  const suppliedBytes = Buffer.from(supplied)
  return expectedBytes.length === suppliedBytes.length &&
    timingSafeEqual(expectedBytes, suppliedBytes)
    ? ip
    : undefined
}

async function readPreflightPayload(response: Response): Promise<unknown> {
  if (!response.headers.get('content-type')?.toLowerCase().startsWith('application/json'))
    throw new Error('Unexpected preflight content type')
  const reader = response.body?.getReader()
  if (!reader) throw new Error('Empty preflight response')
  const chunks: Uint8Array[] = []
  let length = 0
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      length += value.byteLength
      if (length > MAX_PREFLIGHT_BYTES) throw new Error('Preflight response too large')
      chunks.push(value)
    }
    return JSON.parse(Buffer.concat(chunks).toString('utf8'))
  } finally {
    await reader.cancel()
  }
}

/** A protocol failure is not evidence that an application does not exist. */
const UNAVAILABLE: WebAppDocumentRejection = { status: 503 }

/**
 * Only the configured ingress can attest the visitor IP. The Gateway remains
 * the authorization owner; neither browser forwarding headers nor a direct
 * Core request can substitute for its decision.
 */
export async function getWebAppDocumentRejection(
  request: Request,
): Promise<WebAppDocumentRejection | undefined> {
  const pathname = getRouterPathname(new URL(request.url).pathname, env.NEXT_PUBLIC_BASE_PATH)
  if (pathname === APP_UNAVAILABLE_PATH) return { status: 404 }

  const address = parseWebAppAddress(pathname)
  if (!address || address.kind !== 'default' || !env.WEBAPP_ACCESS_PREFLIGHT_URL) return undefined

  const clientIp = authenticatedProxyIp(request)
  if (!clientIp) return UNAVAILABLE

  try {
    const url = new URL(env.WEBAPP_ACCESS_PREFLIGHT_URL)
    if (
      !['http:', 'https:'].includes(url.protocol) ||
      url.username ||
      url.password ||
      url.hash ||
      url.search
    )
      return UNAVAILABLE
    url.searchParams.set('appCode', address.code)
    // oxlint-disable-next-line no-restricted-globals -- Pre-render proxy queries the external Gateway preflight URL with strict size, redirect, and timeout bounds.
    const response = await fetch(url, {
      method: 'GET',
      headers: { Accept: 'application/json', 'X-Forwarded-For': clientIp },
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.timeout(5000),
    })
    if (response.status !== 200 && response.status !== 403 && response.status !== 404)
      return UNAVAILABLE
    const payload = await readPreflightPayload(response)
    if (typeof payload !== 'object' || payload === null) return UNAVAILABLE
    if (
      response.status === 200 &&
      'accessMode' in payload &&
      typeof payload.accessMode === 'string' &&
      isAccessMode(payload.accessMode)
    )
      return undefined
    if (
      response.status === 404 &&
      'code' in payload &&
      payload.code === 'app_not_found' &&
      'status' in payload &&
      payload.status === 404 &&
      'message' in payload &&
      payload.message === 'App not found.'
    )
      return { status: 404, clientIp }
    if (
      response.status === 403 &&
      'code' in payload &&
      payload.code === 'webapp_disabled' &&
      'status' in payload &&
      payload.status === 403
    )
      return { status: 403 }
    return UNAVAILABLE
  } catch {
    // Do not log the URL, ingress proof, visitor IP, or upstream error body.
    return UNAVAILABLE
  }
}
