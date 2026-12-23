import type { RouterUtils } from '@orpc/tanstack-query'
import type { ConsoleClient } from '@/service/console'
import { consoleQueryKeys } from '@/service/console/query-keys'
import { createConsolePolicies } from '@/service/console/query-policies'
import { createPolicyQueryUtils } from '@/service/mutation-policies'

/** `consoleQuery` with the real keys and policies on top of a stubbed client. */
export function createConsoleQuery(client: ConsoleClient): RouterUtils<ConsoleClient> {
  return createPolicyQueryUtils(client, {
    path: ['console'],
    experimental_defaults: createConsolePolicies(consoleQueryKeys),
  })
}
