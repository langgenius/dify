// @vitest-environment node

import fs from 'node:fs'
import path from 'node:path'
import { resolveStartupShell } from '../startup-shell'

const env = vi.hoisted((): Record<string, unknown> => ({ NEXT_PUBLIC_ENABLE_AGENT_V2: true }))
vi.mock('@/env', () => ({ env }))

const webRoot = path.resolve(import.meta.dirname, '../..')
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

it.each(['light', 'dark'])('index.html uses the %s theme colors', (theme) => {
  const html = fs.readFileSync(path.join(webRoot, 'index.html'), 'utf8')
  const tokens = fs.readFileSync(
    path.join(webRoot, `../packages/dify-ui/src/themes/${theme}.css`),
    'utf8',
  )
  const token = (name: string) => new RegExp(`--color-${name}: ([^;]+);`).exec(tokens)?.[1]
  const selector =
    theme === 'dark' ? "\\[data-theme='dark'\\] #app-loading" : '\\n      #app-loading'
  const rule = new RegExp(`${selector} {([^}]*)}`).exec(html)?.[1]

  expect(rule).toContain(`background: ${token('background-body')};`)
  expect(rule).toContain(`--panel: ${token('components-panel-bg')};`)
  expect(rule).toContain(`--auth-page: ${token('background-default-burn')};`)
  expect(rule).toContain(`--auth-card: ${token('background-default-subtle')};`)
})
