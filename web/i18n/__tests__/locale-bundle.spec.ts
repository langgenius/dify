import { changeLanguage } from '../client'
import { createI18n, getRootI18n } from '../instance'
import { loadLocaleBundle } from '../locale-bundle'
import { namespaces } from '../resources'

vi.unmock('react-i18next')
const mocks = vi.hoisted(() => ({ loadNamespace: vi.fn(async () => ({ default: {} })) }))
vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))
vi.mock('../load-resource', () => ({ loadI18nResource: mocks.loadNamespace }))

it('makes every namespace ready at once and keeps it so after a language change', async () => {
  const i18n = getRootI18n()
  await loadLocaleBundle(i18n, 'en-US')

  expect(namespaces.filter((namespace) => !i18n.hasLoadedNamespace(namespace))).toEqual([])
  expect(i18n.t(($) => $['operation.save'], { ns: 'common' })).toBe('Save')

  await changeLanguage('zh-Hans')

  expect(i18n.language).toBe('zh-Hans')
  expect(namespaces.filter((namespace) => !i18n.hasLoadedNamespace(namespace))).toEqual([])
  expect(i18n.t(($) => $['operation.save'], { ns: 'common' })).toBe('保存')
  expect(mocks.loadNamespace).not.toHaveBeenCalled()
})

it('does not download English next to a bundle that already includes it', async () => {
  mocks.loadNamespace.mockClear()
  const i18n = createI18n('zh-Hans')
  await loadLocaleBundle(i18n, 'zh-Hans')

  await i18n.loadNamespaces(['common', 'login'])

  expect(mocks.loadNamespace).not.toHaveBeenCalled()
})
