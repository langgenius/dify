import type { UIMatch } from 'react-router'
import { matchRoutes } from 'react-router'
import { describe, expect, it } from 'vite-plus/test'
import { consoleDatasetsRoute } from '@/app/routes/console-datasets.routes'
import { getMatchedRouteTitle } from '@/app/routes/handle'
import { resolveRouteTitle } from '@/app/routes/title'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

describe('dataset creation document titles', () => {
  it.each([
    ['/datasets/connect', 'Connect to an external knowledge base'],
    ['/datasets/create', 'Create a ready-to-use knowledge base'],
    ['/datasets/create-from-pipeline', 'Build a custom knowledge base'],
    ['/datasets/new/create', 'Create Agent Knowledge Base'],
  ])('provides localized route handle title for %s', async (pathname, expectedTitle) => {
    const matched = matchRoutes([consoleDatasetsRoute], pathname)
    expect(matched).not.toBeNull()

    const uiMatches: UIMatch[] = matched!.map((match, index) => ({
      id: match.route.id ?? String(index),
      pathname: match.pathname,
      params: match.params,
      data: undefined,
      loaderData: undefined,
      handle: match.route.handle,
    }))
    const routeTitle = getMatchedRouteTitle(uiMatches)
    expect(routeTitle).toBeDefined()

    const resolvedTitle = await resolveRouteTitle(routeTitle!, {
      params: matched![matched!.length - 1]!.params,
      searchParams: new URLSearchParams(),
    })
    expect(resolvedTitle).toBe(expectedTitle)
  })
})
