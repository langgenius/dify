// @vitest-environment node

import type { IncomingMessage } from 'node:http'
import type { AddressInfo } from 'node:net'
import type { Rolldown } from 'vite'
import { once } from 'node:events'
import fs from 'node:fs/promises'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { text } from 'node:stream/consumers'
import { build, createServer } from 'vite'
import { getBundledLocale, i18nLocaleFilesPlugin } from '../i18n-locale-files'

describe('i18nLocaleFilesPlugin', () => {
  let root: string

  const userMenu = {
    open: 'Открыть',
    items_one: '{{count}} элемент',
    items_few: '{{count}} элемента',
    items_many: '{{count}} элементов',
    items_other: '{{count}} элемента',
  }
  const contacts = { save: 'Сохранить', hint: '' }

  const write = async (file: string, content: string) => {
    await fs.mkdir(path.dirname(path.join(root, file)), { recursive: true })
    await fs.writeFile(path.join(root, file), content)
  }

  const options = () => ({
    configFile: false as const,
    root,
    base: '/base/',
    logLevel: 'silent' as const,
    plugins: [
      i18nLocaleFilesPlugin({
        localesDir: path.join(root, 'locales'),
        locales: ['en-US', 'ru-RU'],
        defaultLocale: 'en-US',
      }),
    ],
  })

  const buildFiles = async () => {
    const result = (await build({
      ...options(),
      build: {
        write: false,
        minify: false,
        rolldownOptions: { input: path.join(root, 'main.js') },
      },
    })) as Rolldown.RolldownOutput
    const read = (output: (typeof result.output)[number]) =>
      output.type === 'chunk' ? output.code : String(output.source)
    return new Map(result.output.map((output) => [output.fileName, read(output)]))
  }

  beforeEach(async () => {
    root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'i18n-locales-')))
    await write('main.js', `import urls from 'virtual:i18n-locale-files'\nconsole.log(urls)`)
    const files = {
      'en-US/user-menu.json': {
        open: 'Open',
        items_one: '{{count}} item',
        items_other: '{{count}} items',
      },
      'ru-RU/user-menu.json': userMenu,
      'en-US/contacts.json': { save: 'Save', hint: '' },
      'ru-RU/contacts.json': contacts,
    }
    for (const [file, messages] of Object.entries(files))
      await write(`locales/${file}`, JSON.stringify(messages))
  })

  afterEach(() => fs.rm(root, { recursive: true, force: true }))

  it('builds a hashed bundle and single files, and points the application at them', async () => {
    const files = await buildFiles()
    const bundle = [...files.keys()].find((file) => getBundledLocale(file) === 'ru-RU')!
    const prefix = bundle.slice(0, -'.json'.length)

    expect(prefix).toMatch(/^assets\/i18n\/ru-RU\.[0-9a-f]+$/)
    expect(JSON.parse(files.get(bundle)!)).toEqual({ userMenu, contacts })
    expect(JSON.parse(files.get(`${prefix}/user-menu.json`)!)).toEqual(userMenu)
    const code = [...files].find(([file]) => file.endsWith('.js'))![1]
    expect(code).toContain(`"/base/${prefix}"`)
  })

  it('renames only the files of the locale that changed', async () => {
    const before = [...(await buildFiles()).keys()]
    await write('locales/ru-RU/contacts.json', JSON.stringify({ ...contacts, save: 'Записать' }))
    const after = [...(await buildFiles()).keys()]

    const bundles = (files: string[], locale: string) =>
      files.filter((file) => getBundledLocale(file) === locale)
    expect(bundles(after, 'en-US')).toEqual(bundles(before, 'en-US'))
    expect(bundles(after, 'ru-RU')).not.toEqual(bundles(before, 'ru-RU'))
  })

  it('fails the build and names every missing message, plural form and file', async () => {
    const { open: _open, items_few: _few, ...incomplete } = userMenu
    await write('locales/ru-RU/user-menu.json', JSON.stringify(incomplete))
    await fs.rm(path.join(root, 'locales/ru-RU/contacts.json'))

    const error = await buildFiles().then(
      () => '',
      (reason: Error) => reason.message,
    )

    expect(error).toContain('Found 3 missing translations')
    expect(error).toContain('ru-RU/contacts.json')
    expect(error).toContain('ru-RU/user-menu.json: open')
    expect(error).toContain('ru-RU/user-menu.json: items_few')
  })

  it('builds again after an edit while watching, also when the previous build failed', async () => {
    const outDir = path.join(root, 'dist')
    await fs.rm(path.join(root, 'locales/ru-RU/contacts.json'))
    const watcher = (await build({
      ...options(),
      build: {
        outDir,
        minify: false,
        watch: {},
        rolldownOptions: { input: path.join(root, 'main.js') },
      },
    })) as Rolldown.RolldownWatcher
    const results: ('built' | 'failed')[] = []
    watcher.on('event', (event) => {
      if (event.code === 'BUNDLE_END') results.push('built')
      if (event.code === 'ERROR') results.push('failed')
    })
    const waitForResult = (result: 'built' | 'failed') =>
      vi.waitFor(() => expect(results.at(-1)).toBe(result), { timeout: 10_000, interval: 50 })
    const edit = async (messages: Record<string, string>) => {
      results.length = 0
      await write('locales/ru-RU/contacts.json', JSON.stringify(messages))
    }
    const readBuild = async () => {
      const files = await fs.readdir(path.join(outDir, 'assets'), { recursive: true })
      const code = await fs.readFile(
        path.join(
          outDir,
          'assets',
          files.find((file) => file.endsWith('.js'))!,
        ),
        'utf8',
      )
      const prefix = /\/base\/(assets\/i18n\/ru-RU\.[0-9a-f]+)/.exec(code)![1]!
      return JSON.parse(await fs.readFile(path.join(outDir, `${prefix}/contacts.json`), 'utf8'))
    }

    try {
      await waitForResult('failed')
      await edit({ ...contacts, save: 'Записать' })
      await waitForResult('built')
      expect(await readBuild()).toEqual({ ...contacts, save: 'Записать' })

      await edit({ hint: '' })
      await waitForResult('failed')

      await edit(contacts)
      await waitForResult('built')
      expect(await readBuild()).toEqual(contacts)
    } finally {
      await watcher.close()
    }
  }, 40_000)

  it('serves current translations during development', async () => {
    const server = await createServer({
      ...options(),
      server: { port: 0, host: '127.0.0.1', ws: false, watch: null },
      optimizeDeps: { noDiscovery: true },
    })
    try {
      await server.listen()
      const { port } = server.httpServer!.address() as AddressInfo
      const { default: urls } = await server.ssrLoadModule('virtual:i18n-locale-files')
      // The unit setup replaces `fetch`.
      const get = async (file: string) => {
        const request = http.get({ host: '127.0.0.1', port, path: urls['ru-RU'] + file })
        const [response] = (await once(request, 'response')) as [IncomingMessage]
        return { status: response.statusCode, body: await text(response) }
      }

      expect(JSON.parse((await get('.json')).body)).toEqual({ userMenu, contacts })
      await write('locales/ru-RU/contacts.json', JSON.stringify({ save: 'Записать' }))
      expect(JSON.parse((await get('/contacts.json')).body)).toEqual({ save: 'Записать' })
      expect((await get('/unknown.json')).status).toBe(404)
    } finally {
      await server.close()
    }
  })

  it('merges namespaces across multiple localesDirs and rejects duplicate namespace files', async () => {
    await write('ext-locales/en-US/extra-feature.json', JSON.stringify({ title: 'Extra' }))
    await write('ext-locales/ru-RU/extra-feature.json', JSON.stringify({ title: 'Доп' }))

    const createMultiDirConfig = () => ({
      root,
      base: '/base/',
      logLevel: 'silent' as const,
      configFile: false as const,
      plugins: [
        i18nLocaleFilesPlugin({
          localesDirs: [path.join(root, 'locales'), path.join(root, 'ext-locales')],
          locales: ['en-US', 'ru-RU'],
          defaultLocale: 'en-US',
        }),
      ],
    })

    const result = await build({
      ...createMultiDirConfig(),
      build: { write: false, rolldownOptions: { input: path.join(root, 'main.js') } },
    })
    const outputs = Array.isArray(result) ? result : [result]
    const assets = outputs.flatMap((o) => ('output' in o ? o.output : []))
    const extraFile = assets.find((a) => a.fileName.endsWith('/extra-feature.json'))
    expect(extraFile).toBeDefined()

    // Duplicate namespace across two directories must fail fast.
    await write('ext-locales/en-US/contacts.json', JSON.stringify({ save: 'Dup' }))
    await write('ext-locales/ru-RU/contacts.json', JSON.stringify({ save: 'Dup' }))
    await expect(
      build({
        ...createMultiDirConfig(),
        build: { write: false, rolldownOptions: { input: path.join(root, 'main.js') } },
      }),
    ).rejects.toThrow(/Duplicate i18n namespace file "contacts\.json"/)
  })
})
