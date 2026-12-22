import type { RouterUtils } from '@orpc/tanstack-query'
import type { ConsoleClient } from './index'
import { createORPCClient } from '@orpc/client'
import { createTanstackQueryUtils } from '@orpc/tanstack-query'

const unreachableClient = createORPCClient<ConsoleClient>({
  call: async () => {
    throw new Error('Policies may only build Console query keys; call operations from a component.')
  },
})

/**
 * Builds any Console query key from its path alone. Policies use it instead of `consoleQuery`,
 * which would keep every operation in the bundle.
 */
export const consoleQueryKeys = createTanstackQueryUtils(unreachableClient, {
  path: ['console'],
}) as RouterUtils<ConsoleClient>
