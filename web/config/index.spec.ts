// @vitest-environment node

import { resetReg, validPassword, VAR_REGEX } from './index'

async function csrfCookieName(overrides: {
  apiPrefix?: string
  cookieDomain?: string
  cookieNamePrefix?: string
}): Promise<string> {
  vi.resetModules()
  vi.doMock('@/env', () => ({
    env: {
      NEXT_PUBLIC_API_PREFIX: overrides.apiPrefix ?? 'https://api.example.com/console/api',
      NEXT_PUBLIC_COOKIE_DOMAIN: overrides.cookieDomain ?? '',
      NEXT_PUBLIC_COOKIE_NAME_PREFIX: overrides.cookieNamePrefix ?? '',
    },
  }))
  const config = await import('./index')
  return config.CSRF_COOKIE_NAME()
}

describe('CSRF cookie name', () => {
  afterEach(() => {
    vi.doUnmock('@/env')
    vi.resetModules()
  })

  it.each([
    ['', '', 'https://api.example.com/console/api', '__Host-csrf_token'],
    ['dify-', '', 'https://api.example.com/console/api', '__Host-dify-csrf_token'],
    ['', 'example.com', 'https://api.example.com/console/api', 'csrf_token'],
    ['dify-', 'example.com', 'https://api.example.com/console/api', 'dify-csrf_token'],
    ['dify-', '', 'http://localhost:5001/console/api', 'dify-csrf_token'],
  ])(
    'uses prefix %s with cookie domain %s and API prefix %s',
    async (cookieNamePrefix, cookieDomain, apiPrefix, expected) => {
      expect(await csrfCookieName({ apiPrefix, cookieDomain, cookieNamePrefix })).toBe(expected)
    },
  )
})

it.each([
  ['abc12345', true],
  ['ABC12345', true],
  ['p@$$w0rd', true],
  ['abc1234', false],
  ['12345678', false],
  ['abcdefgh', false],
  ['pass word1', false],
  ['password1 ', false],
  ['pass\tword1', false],
])('checks the password policy for %s', (password, valid) => {
  expect(validPassword.test(password)).toBe(valid)
})

describe('workflow variable references', () => {
  beforeEach(() => resetReg())
  afterEach(() => resetReg())

  it.each([
    '{{#1749783300519.text#}}',
    '{{#1749783300519.llm.a.b.c#}}',
    '{{#sys.query#}}',
    '{{#conversation.aaa#}}',
    '{{#env.a#}}',
    '{{#rag.1748945155129.a#}}',
    '{{#rag.shared.bbb#}}',
  ])('matches the complete %s reference', (variable) => {
    expect(variable.match(VAR_REGEX)).toEqual([variable])
  })
})
