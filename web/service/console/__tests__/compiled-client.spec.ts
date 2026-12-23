import type { AnyContractRouter } from '@orpc/contract'
import { consoleRouterContract } from '@dify/contracts/console'
import { createORPCClient } from '@orpc/client'
import { isContractProcedure } from '@orpc/contract'
import { consoleClient, consoleQuery } from '@/service/console'
import { createBrowserLink } from '../browser'

const { request } = vi.hoisted(() => ({
  request: vi.fn<(url: string, init: RequestInit, options: { request: Request }) => unknown>(),
}))
vi.mock('@/service/base', () => ({ request }))

function procedures(router: AnyContractRouter, path: string[] = []): [string[], string][] {
  if (isContractProcedure(router)) return [[path, router['~orpc'].route.path ?? '']]
  return Object.entries(router).flatMap(([member, child]) => procedures(child, [...path, member]))
}

const member = (root: unknown, path: string[]) =>
  path.reduce<unknown>((node, key) => (node as Record<string, unknown>)[key], root)

async function sentRequest(client: unknown, path: string[], input: object) {
  request.mockReset().mockResolvedValue(new Response(null, { status: 204 }))
  await (member(client, path) as (input: object) => Promise<unknown>)(input)
  const sent = request.mock.calls[0]![2].request
  return { body: await sent.text(), headers: [...sent.headers], method: sent.method, url: sent.url }
}

describe('compiled Console client', () => {
  // The contract link sent these requests before operations were compiled from routes.
  const contractClient = createORPCClient(createBrowserLink(consoleRouterContract))
  const all = procedures(consoleRouterContract)

  it('sends the contract request for every operation', async () => {
    expect(all.length).toBeGreaterThan(1000)
    for (const [path, route] of all) {
      const params = Object.fromEntries(
        [...route.matchAll(/\{([^}]+)\}/g)].map(([, name]) => [name, `${name} a/b`]),
      )
      const input = {
        params,
        query: { ids: ['1', '2'], keyword: 'a&b', page: 1 },
        headers: { 'x-test': 'value' },
        body: { name: 'value', nested: { list: [1, null] } },
      }
      const expected = await sentRequest(contractClient, path, input)
      expect(await sentRequest(consoleClient, path, input), path.join('.')).toEqual(expected)
    }
  })

  it('keeps the query key of every operation', () => {
    for (const [path] of all) {
      const query = member(consoleQuery, path) as { key: () => unknown }
      expect(query.key(), path.join('.')).toEqual([['console', ...path], {}])
    }
  })
})
