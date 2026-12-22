import type { RuntimeConfig } from '@dify/openapi-content-mapper'
import type { ConsoleClientContext } from './index'
import { createPolicyQueryUtils } from '@/service/mutation-policies'
import { consoleBrowserLink } from './browser'
import { withOperationRoute } from './operation-routes'
import { consoleQueryKeys } from './query-keys'
import { createConsolePolicies } from './query-policies'

const policies: unknown = createConsolePolicies(consoleQueryKeys)

function policyAt(path: readonly string[]) {
  let node = policies
  for (const member of path) {
    if (typeof node !== 'object' || node === null) return undefined
    node = (node as Record<string, unknown>)[member]
  }
  return node as object | undefined
}

/** Runtime shared by every compiled Console operation. */
const runtime: RuntimeConfig<ConsoleClientContext> = {
  queryKeyPrefix: ['console'],
  call: (operation, input, options) =>
    consoleBrowserLink.call(withOperationRoute(operation.clientPath!, operation), input, {
      ...options,
      context: options.context ?? {},
    }),
  createQueryUtils: (path, call) =>
    createPolicyQueryUtils(call as never, {
      path,
      // Query paths start with the `console` prefix; policies do not.
      experimental_defaults: policyAt(path.slice(1)) as never,
    }),
}

export default runtime
