import type { RouteHandle } from '../../../handle'
import { matchRoutes } from 'react-router'
import { describe, expect, it } from 'vite-plus/test'
import { consoleRoutes } from '../../../console.routes'
import { resolveRouteTitle } from '../../../title'

describe('Skills route metadata', () => {
  it('provides the localized document title for the Skills route', async () => {
    const matches = matchRoutes([consoleRoutes], '/skills') ?? []
    const title = [...matches]
      .reverse()
      .map((match) => (match.route.handle as RouteHandle | undefined)?.title)
      .find((candidate) => candidate !== undefined)

    expect(title).toBeDefined()
    await expect(
      resolveRouteTitle(title!, { params: {}, searchParams: new URLSearchParams() }),
    ).resolves.toBe('Skills')
  })
})
