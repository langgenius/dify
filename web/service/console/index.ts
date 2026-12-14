import type { consoleRouterContract } from '@dify/contracts/console'
import type { ClientLink } from '@orpc/client'
import type { ContractRouterClient } from '@orpc/contract'
import type { JsonifiedClient } from '@orpc/openapi-client'
import type { TanstackQueryOperationContext } from '@orpc/tanstack-query'
import type { OnUploadProgress } from '@/service/xhr-fetch'
import { createORPCClient, DynamicLink } from '@orpc/client'
import { consoleBrowserLink } from './browser'
import { createConsoleQuery } from './query-policies'

export type ConsoleClientContext = TanstackQueryOperationContext & {
  keepalive?: boolean
  handleUnauthorizedLocally?: boolean
  /** The response is an event stream: no time limit on its first frame. */
  stream?: boolean
  onResponseHeaders?: (headers: Headers) => void
  /** Captures the unbuffered streaming Response before OpenAPILink reads the body. */
  onRawResponse?: (response: Response) => void
  /** Reports request-body upload progress; the call is sent over XHR without the default timeout. */
  onUploadProgress?: OnUploadProgress
  /**
   * Server rendering only: HTTP statuses the caller handles itself, such as a detail prefetch the
   * browser repeats and turns into a redirect. They are not reported as server errors.
   */
  expectedErrorStatuses?: readonly number[]
}

export type ConsoleClient = JsonifiedClient<
  ContractRouterClient<typeof consoleRouterContract, ConsoleClientContext>
>

declare global {
  var $consoleServerLink: ClientLink<ConsoleClientContext> | undefined
}

const consoleLink = new DynamicLink<ConsoleClientContext>(() => {
  if (typeof window === 'undefined') {
    if (!globalThis.$consoleServerLink)
      throw new Error(
        'Console server transport is not registered. Import @/service/console/server at the server entrypoint.',
      )
    return globalThis.$consoleServerLink
  }
  return consoleBrowserLink
})

export const consoleClient: ConsoleClient = createORPCClient(consoleLink)
export const consoleQuery = createConsoleQuery(consoleClient)
