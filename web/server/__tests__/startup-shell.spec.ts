// @vitest-environment node

import fs from 'node:fs'
import path from 'node:path'
import { getStartupAttributes, resolveStartupShell } from '../startup-shell'

const env = vi.hoisted((): Record<string, unknown> => ({ NEXT_PUBLIC_ENABLE_AGENT_V2: true }))
vi.mock('@/env', () => ({ env }))

const webRoot = path.resolve(import.meta.dirname, '../..')
const read = (file: string) => fs.readFileSync(path.join(webRoot, file), 'utf8')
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

  it('outlines the sign-in page without a session for console shell-none pages, but not 404 paths', () => {
    Object.assign(env, {
      NEXT_PUBLIC_COOKIE_DOMAIN: undefined,
      NEXT_PUBLIC_API_PREFIX: '/console/api',
    })
    const unauthenticatedHeaders = new Headers({ host: 'web.test:3000' })

    expect(resolveStartupShell('/skills/1', unauthenticatedHeaders)).toBe('auth')
    expect(resolveStartupShell('/datasets/new/create', unauthenticatedHeaders)).toBe('auth')
    expect(resolveStartupShell('/datasets/new/1/documents', unauthenticatedHeaders)).toBe('auth')
    expect(resolveStartupShell('/collaboration-demo', unauthenticatedHeaders)).toBe('auth')
    expect(resolveStartupShell('/nonexistent', unauthenticatedHeaders)).toBeUndefined()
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
  ['/datasets/new', false],
  ['/datasets/1', false],
  ['/app/1', false],
  ['/datasets/create', false],
  ['/apps', false],
])('draws a content panel for %s: %s', (pathname, expected) => {
  const attributes = getStartupAttributes(pathname, cookies('refresh_token=token'))

  expect(attributes['data-startup-panel'] !== undefined).toBe(expected)
})

describe('the startup screen in index.html', () => {
  it.each(['light', 'dark'])('uses the %s theme colors', (theme) => {
    const tokens = read(`../packages/dify-ui/src/themes/${theme}.css`)
    const token = (name: string) => new RegExp(`--color-${name}: ([^;]+);`).exec(tokens)?.[1]
    const selector =
      theme === 'dark' ? "\\[data-theme='dark'\\] #startup-screen" : '\\n      #startup-screen'
    const rule = new RegExp(`${selector} {([^}]*)}`).exec(read('index.html'))?.[1]

    expect(rule).toContain(`background: ${token('background-body')};`)
    expect(rule).toContain(`--panel: ${token('components-panel-bg')};`)
    expect(rule).toContain(`--auth-page: ${token('background-default-burn')};`)
    expect(rule).toContain(`--auth-card: ${token('background-default-subtle')};`)
    expect(rule).toContain(`--mark: ${token('text-quaternary')};`)
  })

  it('draws the letters of the Dify logo', () => {
    const letters = (svg: string) =>
      new Set(Array.from(svg.matchAll(/ d="([^"]+)"/g), ([, d]) => d))

    expect(letters(read('index.html'))).toEqual(letters(read('public/logo/logo.svg')))
  })
})
