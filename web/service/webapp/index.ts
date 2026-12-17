import type { ContractRouterClient } from '@orpc/contract'
import type { JsonifiedClient } from '@orpc/openapi-client'
import type { TanstackQueryOperationContext } from '@orpc/tanstack-query'
import type { webAppContract } from './contract'
import type { WebAppAddress } from '@/service/webapp-address'
import type { OnUploadProgress } from '@/service/xhr-fetch'
import { createORPCClient } from '@orpc/client'
import { webAppBrowserLink } from './browser'
import { createWebAppQuery } from './webapp-query'

export type WebAppClientContext = TanstackQueryOperationContext & {
  /** Pin queries to their App and include this address in their query key. */
  address?: WebAppAddress
  authSession?: number
  headers?: Record<string, string>
  /** Captures the unbuffered streaming Response before OpenAPILink reads the body. */
  onRawResponse?: (response: Response) => void
  onUploadProgress?: OnUploadProgress
  stream?: boolean
  timeout?: false
}

export type WebAppClient = JsonifiedClient<
  ContractRouterClient<typeof webAppContract, WebAppClientContext>
>

export const webAppClient: WebAppClient = createORPCClient(webAppBrowserLink)
// Account-level and App-level Webapp APIs use different auth parameters; the transport handles them separately, while this layer manages queries and caching.
export const webAppQuery = createWebAppQuery(webAppClient)
