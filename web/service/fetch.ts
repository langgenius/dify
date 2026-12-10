import type { AfterResponseHook, BeforeRequestHook, Hooks } from 'ky'
import type { RequestGuard } from './request-guard'
import type { OnUploadProgress } from './xhr-fetch'
import Cookies from 'js-cookie'
// oxlint-disable-next-line no-restricted-imports -- Low-level HTTP transport primitive wraps ky as the shared client boundary.
import ky from 'ky'
import {
  API_PREFIX,
  CSRF_COOKIE_NAME,
  CSRF_HEADER_NAME,
  PASSPORT_HEADER_NAME,
  PUBLIC_API_PREFIX,
  WEB_APP_SHARE_CODE_HEADER_NAME,
} from '@/config'
import { markErrorHandled } from './handled-error'
import { httpErrorFromResponse, isHttpErrorStatus } from './http-error'
import { captureRequestGuard } from './request-guard'
import { getWebAppPublicApiPath, resolveWebAppAddress } from './webapp-address'
import { captureWebAppAuthSession, getWebAppAccessToken, getWebAppPassport } from './webapp-auth'

export type IOtherOptions = {
  isPublicAPI?: boolean
  /** Account-wide Web APIs authenticate with the login Cookie, without an App Passport. */
  isWebAppAccountAPI?: boolean
  needAllResponseContent?: boolean
  /** Lets the caller handle a regular 401 without triggering Console session recovery. */
  handleUnauthorizedLocally?: boolean
  /** If true, behaves like standard fetch: no URL prefix, returns raw Response */
  fetchCompat?: boolean
  request?: Request
  /** Sends the request over XHR to report request-body upload progress. */
  onUploadProgress?: OnUploadProgress
  /**
   * `false` lifts the time limit on the response headers. Event streams send their headers with
   * the first frame, which can take longer than the limit; abort them through their signal.
   */
  timeout?: false
}

const TIME_OUT = 100000

const ContentType = {
  json: 'application/json',
  audio: 'audio/mpeg',
  download: 'application/octet-stream', // for download
  downloadZip: 'application/zip', // for download
}

type FetchOptionType = Omit<RequestInit, 'body'> & {
  params?: Record<string, string | number | boolean | undefined>
  body?: BodyInit | Record<string, unknown> | null
}

const afterResponse204: AfterResponseHook = async ({ response }) => {
  if (response.status === 204) {
    return new Response(JSON.stringify({ result: 'success' }), {
      status: 200,
      headers: { 'Content-Type': ContentType.json },
    })
  }
}

/**
 * Error feedback belongs to the query cache and the request's owners; the transport only marks
 * failures a request guard presented, or that settle after the guarded surface is gone.
 */
const afterResponseErrorCode = (
  requestGuard: RequestGuard | undefined,
  assertAuthSessionCurrent: () => void,
): AfterResponseHook => {
  return async ({ response }) => {
    if (!isHttpErrorStatus(response.status)) return
    const error = await httpErrorFromResponse(response)
    assertAuthSessionCurrent()
    if (
      requestGuard?.handleError(response.status, error.data, error) ||
      requestGuard?.isActive() === false
    )
      markErrorHandled(error)
    throw error
  }
}

const beforeRequestPublicWithCode: BeforeRequestHook = ({ request }) => {
  if (!request.headers.has('Authorization')) {
    const accessToken = getWebAppAccessToken()
    if (accessToken) request.headers.set('Authorization', `Bearer ${accessToken}`)
    else request.headers.delete('Authorization')
  }
  const address = resolveWebAppAddress()
  if (!address) return
  request.headers.set(WEB_APP_SHARE_CODE_HEADER_NAME, address.code)
  request.headers.set(PASSPORT_HEADER_NAME, getWebAppPassport(address))
}

const baseHooks: Hooks = {
  afterResponse: [afterResponse204],
}

const baseClient = ky.create({
  hooks: baseHooks,
  throwHttpErrors: isHttpErrorStatus,
  timeout: TIME_OUT,
})

/** Internal low-level HTTP primitive used by the shared request transport in `./base`. */
async function base<T>(
  url: string,
  options: FetchOptionType = {},
  otherOptions: IOtherOptions = {},
): Promise<T> {
  // In fetchCompat mode, skip baseOptions to avoid overriding Request object's method, headers,
  const baseOptions = otherOptions.fetchCompat
    ? ({
        mode: 'cors',
        credentials: 'include', // always send cookies、HTTP Basic authentication.
        redirect: 'follow',
      } as const)
    : ({
        mode: 'cors',
        credentials: 'include', // always send cookies、HTTP Basic authentication.
        headers: new Headers({
          'Content-Type': ContentType.json,
        }),
        method: 'GET',
        redirect: 'follow',
      } as const)
  const { params, body, headers: headersFromProps, ...init } = { ...baseOptions, ...options }

  const {
    isPublicAPI = false,
    needAllResponseContent,
    fetchCompat = false,
    request,
    onUploadProgress,
    timeout,
  } = otherOptions
  const requestGuard = captureRequestGuard(url, isPublicAPI, request?.method || init.method)
  requestGuard?.beforeRequest()
  const isAuthSessionCurrent = isPublicAPI ? captureWebAppAuthSession() : () => true
  const assertAuthSessionCurrent = () => {
    if (!isAuthSessionCurrent())
      throw new DOMException('The Web App account changed.', 'AbortError')
  }

  const headers = new Headers(headersFromProps || {})
  const apiBase = isPublicAPI ? PUBLIC_API_PREFIX : API_PREFIX

  const fetchPathname = isPublicAPI
    ? apiBase + getWebAppPublicApiPath(resolveWebAppAddress(), url)
    : apiBase + (url.startsWith('/') ? url : `/${url}`)
  headers.set(CSRF_HEADER_NAME, Cookies.get(CSRF_COOKIE_NAME()) || '')

  const client = baseClient.extend({
    hooks: {
      ...baseHooks,
      beforeRequest: [
        ...(baseHooks.beforeRequest || []),
        assertAuthSessionCurrent,
        isPublicAPI && !otherOptions.isWebAppAccountAPI && beforeRequestPublicWithCode,
      ].filter((h): h is BeforeRequestHook => Boolean(h)),
      afterResponse: [
        assertAuthSessionCurrent,
        ...(baseHooks.afterResponse || []),
        afterResponseErrorCode(requestGuard, assertAuthSessionCurrent),
      ],
    },
  })

  const res = await client(request ? request.clone() : fetchPathname, {
    ...init,
    headers,
    credentials: options.credentials || 'include',
    retry: {
      methods: [],
    },
    // Event streams and uploads with progress (as the legacy XHR) have no client-side timeout.
    ...(timeout === false || onUploadProgress ? { timeout: false as const } : {}),
    ...(!fetchCompat ? { json: body } : { body: body as BodyInit }),
    searchParams: !fetchCompat ? params : undefined,
    async fetch(resource: RequestInfo | URL, options?: RequestInit) {
      if (resource instanceof Request && options) {
        const mergedHeaders = new Headers(options.headers || {})
        resource.headers.forEach((value, key) => {
          mergedHeaders.append(key, value)
        })
        options.headers = mergedHeaders
      }
      if (onUploadProgress) {
        const { createXhrFetch } = await import('./xhr-fetch')
        return createXhrFetch(onUploadProgress)(resource, options)
      }
      // oxlint-disable-next-line no-restricted-properties -- Low-level HTTP transport delegates non-progress requests to the browser fetch API.
      return globalThis.fetch(resource, options)
    },
  })

  if (needAllResponseContent || fetchCompat) return res as T
  const contentType = res.headers.get('content-type')
  if (
    contentType &&
    [ContentType.download, ContentType.audio, ContentType.downloadZip].includes(contentType)
  ) {
    return (await res.blob()) as T
  }

  const result = (await res.json()) as T
  assertAuthSessionCurrent()
  return result
}

export { base }
