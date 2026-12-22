import { changeLanguage } from '../client'
import { getRootI18n } from '../instance'
import { loadLocaleBundle } from '../locale-bundle'
import { namespaces } from '../resources'

vi.unmock('react-i18next')
const mocks = vi.hoisted(() => ({ loadNamespace: vi.fn(async () => ({ default: {} })) }))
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
