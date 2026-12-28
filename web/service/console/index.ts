import type { consoleRouterContract } from '@dify/contracts/console'
import type { ContractRouterClient } from '@orpc/contract'
import type { JsonifiedClient } from '@orpc/openapi-client'
import type { TanstackQueryOperationContext } from '@orpc/tanstack-query'
import type { OnUploadProgress } from '@/service/xhr-fetch'
import { createORPCClient } from '@orpc/client'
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
  expectedErrorStatuses?: readonly number[]
}

export type ConsoleClient = JsonifiedClient<
  ContractRouterClient<typeof consoleRouterContract, ConsoleClientContext>
>

export const consoleClient: ConsoleClient = createORPCClient(consoleBrowserLink)
export const consoleQuery = createConsoleQuery(consoleClient)
