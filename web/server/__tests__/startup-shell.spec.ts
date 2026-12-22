// @vitest-environment node

import { getStartupAttributes, resolveStartupShell } from '../startup-shell'

const env = vi.hoisted((): Record<string, unknown> => ({ NEXT_PUBLIC_ENABLE_AGENT_V2: true }))
vi.mock('@/env', () => ({ env }))

const cookies = (cookie: string) => new Headers({ cookie })

describe('resolveStartupShell', () => {
  it.each([
    ['/', 'main'],
    ['/apps', 'main'],
    ['/datasets/create', 'main'],
    ['/app/1/workflow', 'detail-expand'],
    ['/datasets/1/documents', 'detail-expand'],
    ['/skills/1', undefined],
    ['/signin', 'auth'],
    ['/account/oauth/authorize', 'auth'],
    ['/account', undefined],
    ['/chat/token', undefined],
  ])('outlines %s as %s', (pathname, shell) => {
    expect(resolveStartupShell(pathname, cookies('refresh_token=token'))).toBe(shell)
  })

  it('keeps the detail sidebar collapsed when the visitor collapsed it', () => {
    const headers = cookies('__Host-refresh_token=token; console-detail-sidebar-mode=collapse')

    expect(resolveStartupShell('/app/1/workflow', headers)).toBe('detail-collapse')
    expect(resolveStartupShell('/apps', headers)).toBe('main')
  })

  it.each([
    ['the API is on the same host', { NEXT_PUBLIC_API_PREFIX: '/console/api' }, 'auth'],
    ['the API is on another host', { NEXT_PUBLIC_API_PREFIX: 'https://api.test/console/api' }],
    [
      'an API on another host shares its cookies',
      { NEXT_PUBLIC_API_PREFIX: 'https://api.test/console/api', NEXT_PUBLIC_COOKIE_DOMAIN: '1' },
      'auth',
    ],
  ])('outlines the sign-in page without a session only if %s', (_, values, shell?) => {
    Object.assign(env, { NEXT_PUBLIC_COOKIE_DOMAIN: undefined }, values)

    expect(resolveStartupShell('/apps', new Headers({ host: 'web.test:3000' }))).toBe(shell)
  })
})

it.each([
  ['/app/1/logs', true],
  ['/app/1/configuration', true],
  ['/app/1/workflow', false],
  ['/datasets/1/documents', true],
  ['/datasets/1/documents/2', true],
  ['/datasets/1/settings', true],
  ['/datasets/1/documents/create-from-pipeline', false],
  ['/datasets/1/pipeline', false],
  ['/datasets/1/hitTesting', false],
  ['/datasets/new/1/documents', false],
  ['/datasets/create', false],
  ['/apps', false],
])('draws a content panel for %s: %s', (pathname, expected) => {
  const attributes = getStartupAttributes(pathname, cookies('refresh_token=token'))

  expect(attributes['data-startup-panel'] !== undefined).toBe(expected)
})
