// @vitest-environment node

import fs from 'node:fs'
import path from 'node:path'
import { startupScreenPlugin } from '../startup-screen'

const webRoot = path.resolve(import.meta.dirname, '../../..')
const read = (file: string) => fs.readFileSync(path.join(webRoot, file), 'utf8')

async function renderIndexHtml(html = read('index.html')) {
  const hook = startupScreenPlugin(webRoot, ['en-US', 'zh-Hans']).transformIndexHtml
  if (!hook || typeof hook !== 'object') throw new TypeError('Expected a transformIndexHtml object')
  const handler = hook.handler as unknown as (html: string) => Promise<string>
  return handler(html)
}

describe('startupScreenPlugin', () => {
  it('puts the whole startup screen into index.html', async () => {
    const html = await renderIndexHtml()

    expect(html).toContain('<div id="startup-screen">')
    expect(html).toContain('#startup-screen {')
    expect(html).not.toContain('<!-- startup-screen -->')
    expect(html).not.toContain('/* startup-screen.css */')
  })

  it('draws the letters of the Dify logo', async () => {
    const html = await renderIndexHtml()
    const letters = Array.from(read('public/logo/logo.svg').matchAll(/ d="([^"]+)"/g), ([, d]) => d)

    expect(letters.length).toBeGreaterThan(0)
    expect(letters.filter((letter) => !html.includes(` d="${letter}"`))).toEqual([])
  })

  it('includes the failure message in every locale', async () => {
    const html = await renderIndexHtml()
    const json = /id="startup-messages">(.+)<\/script>/.exec(html)?.[1]

    expect(JSON.parse(json!)).toEqual({
      'en-US': [expect.stringContaining('connection'), 'Retry'],
      'zh-Hans': [expect.any(String), expect.any(String)],
    })
  })

  it('fails the build when index.html has no place for it', async () => {
    await expect(renderIndexHtml('<html></html>')).rejects.toThrow('index.html has no')
  })
})

it.each(['light', 'dark'])('startup-screen.css uses the %s theme colors', (theme) => {
  const css = read('app/components/base/startup-screen/startup-screen.css')
  const tokens = read(`../packages/dify-ui/src/themes/${theme}.css`)
  const token = (name: string) => new RegExp(`--color-${name}: ([^;]+);`).exec(tokens)?.[1]
  const selector =
    theme === 'dark' ? "\\[data-theme='dark'\\] #startup-screen" : '\\n#startup-screen'
  const rule = new RegExp(`${selector} {([^}]*)}`).exec(css)?.[1]

  expect(rule).toContain(`background: ${token('background-body')};`)
  expect(rule).toContain(`--panel: ${token('components-panel-bg')};`)
  expect(rule).toContain(`--auth-page: ${token('background-default-burn')};`)
  expect(rule).toContain(`--auth-card: ${token('background-default-subtle')};`)
  expect(rule).toContain(`--mark: ${token('text-quaternary')};`)
  expect(rule).toContain(`--text: ${token('text-secondary')};`)
  expect(rule).toContain(`--button: ${token('components-button-primary-bg')};`)
})
