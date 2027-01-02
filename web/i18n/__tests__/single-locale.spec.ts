// @vitest-environment node

import { createI18n } from '../instance'

vi.unmock('react-i18next')
const mocks = vi.hoisted(() => ({ requested: [] as string[] }))
vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))
vi.mock('../load-resource', async (importOriginal) => {
  const original = await importOriginal<typeof import('../load-resource')>()
  return {
    loadI18nResource: (...args: Parameters<typeof original.loadI18nResource>) => {
      mocks.requested.push(args.join('/'))
      return original.loadI18nResource(...args)
    },
  }
})

it('requests a namespace in the current language only', async () => {
  const i18n = createI18n('ja-JP')
  await i18n.loadNamespaces(['login'])

  expect(mocks.requested).toEqual(['ja-JP/login'])
  expect(i18n.exists('signBtn', { ns: 'login' })).toBe(true)
})
