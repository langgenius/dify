import { consoleRouterContract } from '@dify/contracts/api/console/router.gen'
import { contract as openapiContract } from '@dify/contracts/api/openapi/orpc.gen'
import { contract as serviceContract } from '@dify/contracts/api/service/orpc.gen'
import { contract as webContract } from '@dify/contracts/api/web/orpc.gen'
import { describe, expect, it } from 'vite-plus/test'

type ErrorMapEntry = { status?: number; data?: unknown }

const errorEntries = (contract: unknown, trail: string[] = []): [string, ErrorMapEntry][] => {
  if (typeof contract !== 'object' || contract === null) return []
  const definition = (contract as { '~orpc'?: { errorMap?: Record<string, ErrorMapEntry> } })[
    '~orpc'
  ]
  if (definition)
    return Object.entries(definition.errorMap ?? {}).map(([code, entry]) => [
      `${trail.join('.')} ${code}`,
      entry,
    ])
  return Object.entries(contract).flatMap(([key, child]) => errorEntries(child, [...trail, key]))
}

describe('generated oRPC error maps', () => {
  it.each([
    ['console', consoleRouterContract],
    ['openapi', openapiContract],
    ['service', serviceContract],
    ['web', webContract],
  ])('gives every documented %s error a status and a body schema', (_name, contract) => {
    const incomplete = errorEntries(contract)
      .filter(([, entry]) => typeof entry.status !== 'number' || entry.data === undefined)
      .map(([name]) => name)

    expect(incomplete).toEqual([])
  })

  // /openapi/v1 documents no per-operation business errors yet: its guards raise only
  // errors the surfaces treat as generic, which the open default error covers.
  it.each([
    ['console', consoleRouterContract],
    ['service', serviceContract],
    ['web', webContract],
  ])('declares business errors on %s operations', (_name, contract) => {
    expect(errorEntries(contract).length).toBeGreaterThan(0)
  })
})
