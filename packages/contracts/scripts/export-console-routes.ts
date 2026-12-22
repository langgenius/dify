/**
 * Writes the Console contract's routes to stdout as a minimal OpenAPI document. The Web build
 * reads it to compile `consoleClient` and `consoleQuery`, so it needs neither Python nor a
 * tracked specification, and the routes cannot differ from the contract types.
 */
import type { AnyContractRouter } from '@orpc/contract'
import { isContractProcedure } from '@orpc/contract'
import { consoleRouterContract } from '../console.ts'

const paths: Record<string, Record<string, object>> = {}

function collect(router: AnyContractRouter, clientPath: string[]) {
  if (!isContractProcedure(router)) {
    for (const [member, child] of Object.entries(router)) collect(child, [...clientPath, member])
    return
  }
  const { method, path, inputStructure } = router['~orpc'].route
  const name = clientPath.join('.')
  // The Web transport rebuilds each route from this document and assumes the detailed structure.
  if (!method || !path || inputStructure !== 'detailed')
    throw new Error(`Console procedure ${name} needs a method, a path and detailed input`)
  const operations = (paths[path] ??= {})
  const key = method.toLowerCase()
  if (operations[key]) throw new Error(`Two Console procedures use ${method} ${path}`)
  operations[key] = { 'x-client-path': clientPath }
}

collect(consoleRouterContract, [])
process.stdout.write(
  JSON.stringify({ openapi: '3.1.0', info: { title: 'Dify Console routes', version: '1' }, paths }),
)
