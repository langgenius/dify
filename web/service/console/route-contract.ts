import type { HTTPMethod, HTTPPath } from '@orpc/client'
import type { AnyContractRouter } from '@orpc/contract'
import { consoleRoutes } from '@dify/contracts/api/console/routes.gen'
import { getContractRouter, isContractProcedure, oc } from '@orpc/contract'
import { loadConsoleErrorMap } from './defined-errors'

function toContract(routes: typeof consoleRoutes | string): AnyContractRouter {
  if (typeof routes === 'string') {
    const [method, path] = routes.split(' ')
    return oc.route({
      method: method as HTTPMethod,
      path: path as HTTPPath,
      inputStructure: 'detailed',
    })
  }
  return Object.fromEntries(
    Object.entries(routes).map(([member, child]) => [member, toContract(child)]),
  )
}

/** Enough of the Console contract to send requests. The schemas would add over 100 KB to a page. */
export const consoleRouteContract = toContract(consoleRoutes)

export async function loadRouteErrors(path: readonly string[]) {
  const procedure = getContractRouter(consoleRouteContract, path)
  if (!isContractProcedure(procedure)) return undefined
  const { method, path: url } = procedure['~orpc'].route
  return loadConsoleErrorMap(`${method} ${url}`)
}
