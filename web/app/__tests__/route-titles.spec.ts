import type { UIMatch } from 'react-router'
import { matchRoutes } from 'react-router'
import { getMatchedRouteTitle } from '../routes/handle'
import { appRoutes } from '../routes/router'
import { resolveRouteTitle } from '../routes/title'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

async function resolveTitleAt(url: string) {
  const parsed = new URL(url, 'http://localhost')
  const matches = matchRoutes(appRoutes, parsed.pathname) ?? []
  const uiMatches: UIMatch[] = matches.map((match) => ({
    id: match.route.id ?? '',
    pathname: match.pathname,
    params: match.params,
    data: undefined,
    loaderData: undefined,
    handle: match.route.handle,
  }))
  const title = getMatchedRouteTitle(uiMatches)
  if (!title) return undefined
  const params = matches.at(-1)?.params ?? {}
  return resolveRouteTitle(title, { params, searchParams: parsed.searchParams })
}

describe('fixed route titles', () => {
  it.each([
    ['/reset-password', 'Reset Password'],
    ['/reset-password/check-code', 'Check your email'],
    ['/reset-password/set-password', 'Set a password'],
    ['/webapp-reset-password', 'Reset Password'],
    ['/webapp-reset-password/check-code', 'Check your email'],
    ['/webapp-reset-password/set-password', 'Set a password'],
    ['/webapp-signin', 'Login'],
    ['/signup', 'Create your account'],
    ['/signup/check-code', 'Check your email'],
    ['/signup/set-password', 'Set a password'],
    ['/signin/check-code', 'Check your email'],
    ['/install', 'Setting up an admin account'],
    ['/init', 'Admin initialization password'],
    ['/oauth-callback', 'Sign in'],
    ['/agents', 'Agents'],
    ['/apps', 'Studio'],
    ['/', 'Home'],
    ['/published-apps', 'Published apps'],
    ['/collaboration-demo', 'Team collaboration demo'],
    ['/external-agent/agent-1/monitoring', 'Monitoring'],
    ['/external-agent/agent-1/overview', 'Overview'],
    ['/connections', 'My connections'],
    ['/my-account', 'My Account'],
    ['/my-apps', 'My apps'],
    ['/chat/token-1/migrate-conversations', 'Earlier data'],
    ['/create-workspace', 'Create a workspace'],
    ['/log-exports/ws-1/workflow/app-1/task-1', 'Export logs'],
    ['/marketplace', 'Marketplace'],
    ['/skills', 'Skills'],
  ])('provides the localized title for %s', async (pathname, expectedTitle) => {
    await expect(resolveTitleAt(pathname)).resolves.toBe(expectedTitle)
  })

  it('provides dynamic provider connection title', async () => {
    await expect(resolveTitleAt('/connections/github')).resolves.toContain('github')
  })
})

describe('sign-in route title', () => {
  it.each([
    ['/signin', 'Sign in'],
    ['/signin?step=next', 'One more step'],
    ['/signin?step=next&step=ignored', 'One more step'],
  ])('resolves title for %s', async (url, expectedTitle) => {
    await expect(resolveTitleAt(url)).resolves.toBe(expectedTitle)
  })
})
