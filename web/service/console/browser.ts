import type { ClientLink } from '@orpc/client'
import type { AnyContractRouter } from '@orpc/contract'
import type { ConsoleClientContext } from './index'
import type { OnUploadProgress } from '@/service/xhr-fetch'
import { onError } from '@orpc/client'
import { OpenAPILink } from '@orpc/openapi-client/fetch'
import { API_PREFIX } from '@/config'
// oxlint-disable-next-line no-restricted-imports -- The Console HTTP adapter must preserve existing auth refresh, CSRF, and error handling.
import { request } from '@/service/base'
import { reportClientError } from '@/service/client-error'
import { validateDefinedErrors } from './defined-errors'
import { normalizeConsoleOpenAPIURL } from './openapi-url'
import { consoleRouteContract, loadRouteErrors } from './route-contract'

type ConsoleTransportOptions = {
  handleUnauthorizedLocally?: boolean
  onUploadProgress?: OnUploadProgress
  timeout?: false
}

/** Sends a same-origin request using the Console CSRF, refresh-token, and error transport. */
export function fetchWithConsoleSession(
  input: Request,
  init?: RequestInit,
  options?: ConsoleTransportOptions,
): Promise<Response> {
  return request<Response>(input.url, init, {
    fetchCompat: true,
    request: input,
    handleUnauthorizedLocally: options?.handleUnauthorizedLocally,
    onUploadProgress: options?.onUploadProgress,
    timeout: options?.timeout,
  })
}

export function createBrowserLink(
  contract: AnyContractRouter,
  errors: Parameters<typeof validateDefinedErrors>[0] = contract,
): ClientLink<ConsoleClientContext> {
  return new OpenAPILink<ConsoleClientContext>(contract, {
    url: () => new URL(API_PREFIX, window.location.origin),
    fetch: async (input, init, options) => {
      const requestInit = options.context.keepalive ? { ...init, keepalive: true } : init
      const normalizedURL = normalizeConsoleOpenAPIURL(input.url)
      const normalizedRequest =
        normalizedURL === input.url ? input : new Request(normalizedURL, input)
      const response = await fetchWithConsoleSession(normalizedRequest, requestInit, {
        handleUnauthorizedLocally: options.context.handleUnauthorizedLocally,
        onUploadProgress: options.context.onUploadProgress,
        timeout: options.context.stream ? false : undefined,
      })
      options.context.onResponseHeaders?.(response.headers)
      if (options.context.onRawResponse) {
        options.context.onRawResponse(response)
        return new Response(null, { status: 204 })
      }
      return response
    },
    interceptors: [validateDefinedErrors(errors), onError((error) => reportClientError(error))],
  })
}

export const consoleBrowserLink = createBrowserLink(consoleRouteContract, loadRouteErrors)
