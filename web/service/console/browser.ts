import type { ClientLink, ClientOptions, HTTPMethod, HTTPPath } from '@orpc/client'
import type { AnyContractRouter } from '@orpc/contract'
import type { ConsoleClientContext } from './index'
import type { OnUploadProgress } from '@/service/xhr-fetch'
import { onError } from '@orpc/client'
import { oc } from '@orpc/contract'
import { OpenAPILink } from '@orpc/openapi-client/fetch'
import { API_PREFIX } from '@/config'
// oxlint-disable-next-line no-restricted-imports -- The Console HTTP adapter must preserve existing auth refresh, CSRF, and error handling.
import { request } from '@/service/base'
import { reportClientError } from '@/service/client-error'
import { loadConsoleErrorMap, validateDefinedErrors } from './defined-errors'
import { normalizeConsoleOpenAPIURL } from './openapi-url'
import { operationRoute } from './operation-routes'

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

/**
 * Calls one compiled operation. Only its method and path are needed to build the request, and its
 * documented errors load only after a request fails.
 */
export const consoleBrowserLink: ClientLink<ConsoleClientContext> = {
  call(
    path: readonly string[],
    input: unknown,
    options: ClientOptions<ConsoleClientContext>,
  ): Promise<unknown> {
    const route = operationRoute(path)
    const procedure = oc.route({
      method: route.method.toUpperCase() as HTTPMethod,
      path: route.path as HTTPPath,
      inputStructure: 'detailed',
    })
    const contract = path.reduceRight<AnyContractRouter>(
      (child, member) => ({ [member]: child }),
      procedure,
    )
    return createBrowserLink(contract, () => loadConsoleErrorMap(path[0]!, route)).call(
      path,
      input,
      options,
    )
  },
}
