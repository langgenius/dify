// @vitest-environment node

import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { createServer } from 'vite'
import { fillMissingMessages, i18nLocaleBundlesPlugin } from '../i18n-locale-bundles'

describe('fillMissingMessages', () => {
  it('keeps translations and fills untranslated messages with English', () => {
    expect(
      fillMissingMessages(
        { save: '保存', hint: '' },
        { save: 'Save', hint: 'Hint', new: 'New' },
        'zh-Hans',
      ),
    ).toEqual({ save: '保存', hint: '', new: 'New' })
  })

  it('fills every plural form the locale selects, not only the English ones', () => {
    const filled = fillMissingMessages(
      { files_one: 'файл' },
      { files_one: '{{count}} file', files_other: '{{count}} files' },
      'ru-RU',
    )

    expect(filled).toMatchObject({
      files_one: 'файл',
      files_few: '{{count}} files',
      files_many: '{{count}} files',
      files_other: '{{count}} files',
    })
  })
})

describe('i18nLocaleBundlesPlugin', () => {
  let root: string

  beforeEach(async () => {
    root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'i18n-locales-')))
    const files = {
      'en-US/user-menu.json': {
        open: 'Open',
        items_one: '{{count}} item',
        items_other: '{{count}} items',
      },
      'ru-RU/user-menu.json': { items_one: '{{count}} элемент' },
      'en-US/contacts.json': { save: 'Save', cancel: 'Cancel' },
      'ru-RU/contacts.json': { save: 'Сохранить' },
    }
    for (const [file, messages] of Object.entries(files)) {
      await fs.mkdir(path.dirname(path.join(root, file)), { recursive: true })
      await fs.writeFile(path.join(root, file), JSON.stringify(messages))
    }
  })

  afterEach(() => fs.rm(root, { recursive: true, force: true }))

  it('serves the same filled messages in single files and in the bundle', async () => {
    const server = await createServer({
      configFile: false,
      root,
      logLevel: 'silent',
      server: { middlewareMode: true, ws: false, watch: null },
      optimizeDeps: { noDiscovery: true },
      plugins: [
        i18nLocaleBundlesPlugin({
          localesDir: root,
          locales: ['en-US', 'ru-RU'],
          defaultLocale: 'en-US',
          partialNamespaceLocales: { contacts: ['en-US'] },
        }),
      ],
    })
    try {
      const load = async (id: string) => (await server.ssrLoadModule(id)).default
      const userMenu = {
        open: 'Open',
        items_one: '{{count}} элемент',
        items_few: '{{count}} items',
        items_many: '{{count}} items',
        items_other: '{{count}} items',
      }
      const contacts = { save: 'Save', cancel: 'Cancel' }

      expect(await load('/ru-RU/user-menu.json')).toEqual(userMenu)
      expect(await load('/ru-RU/contacts.json')).toEqual(contacts)
      expect(await load('virtual:i18n-locale-bundle/ru-RU')).toEqual({ userMenu, contacts })
    } finally {
      await server.close()
    }
  })
})
