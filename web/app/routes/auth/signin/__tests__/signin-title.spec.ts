import { resolveSignInTitle } from '../signin-title'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

describe('resolveSignInTitle', () => {
  it.each([
    { search: '', expected: 'Sign in' },
    { search: 'step=next', expected: 'One more step' },
    { search: 'step=other', expected: 'Sign in' },
  ])('resolves the sign-in title for query "$search"', async ({ search, expected }) => {
    await expect(
      resolveSignInTitle({
        params: {},
        searchParams: new URLSearchParams(search),
      }),
    ).resolves.toBe(expected)
  })
})
