// @vitest-environment node

import { resolveRequestLocale } from '@/server/html'

describe('server locale', () => {
  it('prefers the locale cookie over the browser language', () => {
    const headers = new Headers({
      cookie: 'locale=zh-Hans',
      'accept-language': 'en-US',
    })

    expect(resolveRequestLocale(headers)).toBe('zh-Hans')
  })

  it.each([undefined, 'bad value'])(
    'uses the default language for an absent or unusable preference: %s',
    (locale) => {
      const headers = new Headers(
        locale ? { cookie: `locale=${encodeURIComponent(locale)}` } : undefined,
      )

      expect(resolveRequestLocale(headers)).toBe('en-US')
    },
  )

  it.each([
    ['en_US', 'en-US'],
    ['zh_Hans', 'zh-Hans'],
    ['ja_JP', 'ja-JP'],
    ['ZH-hans', 'zh-Hans'],
  ])('normalizes the saved locale %s to %s', (saved, expected) => {
    const headers = new Headers({ cookie: `locale=${saved}` })

    expect(resolveRequestLocale(headers)).toBe(expected)
  })

  it.each(['en--US', 'en_US_invalid', '*', 'zz-ZZ'])(
    'falls back for an unusable cookie without consulting the browser: %s',
    (saved) => {
      const headers = new Headers({
        cookie: `locale=${saved}`,
        'accept-language': 'ja-JP',
      })

      expect(resolveRequestLocale(headers)).toBe('en-US')
    },
  )

  it.each([
    ['en--US,ja-JP;q=0.9,en-US;q=0.8', 'ja-JP'],
    ['ja-JP,en-US;q=0.8,*;q=0.5', 'ja-JP'],
    ['en-US;q=0.5,zh-CN;q=0.9', 'zh-Hans'],
    ['*,en--US;q=0.5', 'en-US'],
    ['ja-JP;q=0,en-US;q=0.5', 'en-US'],
  ])('negotiates valid header preferences from %s', (header, expected) => {
    const headers = new Headers({ 'accept-language': header })

    expect(resolveRequestLocale(headers)).toBe(expected)
  })
})
