// @vitest-environment node

import { loadI18nResource } from '../load-resource'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

describe('locale resource loading', () => {
  it.each([
    ['en_US', 'Save'],
    ['zh_Hans', '保存'],
    ['ja_JP', '保存'],
    ['ZH-hans', '保存'],
    ['en--US', 'Save'],
    ['unsupported', 'Save'],
  ])('loads usable translations for %s', async (locale, expected) => {
    const resource = await loadI18nResource(locale, 'common')

    expect(resource.default).toMatchObject({ 'operation.save': expected })
  })

  it.each([
    ['en-US', 'Cancel'],
    ['zh_Hans', '取消'],
    ['ja_JP', 'キャンセル'],
    ['fr-FR', 'Annuler'],
    ['tr-TR', 'İptal'],
  ])('loads Contacts translations for %s', async (locale, expected) => {
    const resource = await loadI18nResource(locale, 'contacts')

    expect(resource.default).toMatchObject({ 'action.cancel': expected })
  })
})
