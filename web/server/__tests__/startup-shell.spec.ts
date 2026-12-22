// @vitest-environment node

import fs from 'node:fs'
import path from 'node:path'
import { resolveStartupShell } from '../startup-shell'

const webRoot = path.resolve(import.meta.dirname, '../..')
const cookies = (cookie: string) => new Headers({ cookie })

describe('resolveStartupShell', () => {
  it.each([
    ['/', 'main'],
    ['/apps', 'main'],
    ['/datasets/create', 'main'],
    ['/app/1/workflow', 'detail-expand'],
    ['/datasets/1/documents', 'detail-expand'],
    ['/skills/1', undefined],
    ['/signin', undefined],
    ['/chat/token', undefined],
  ])('outlines %s as %s', (pathname, shell) => {
    expect(resolveStartupShell(pathname, cookies('refresh_token=token'))).toBe(shell)
  })

  it('keeps the detail sidebar collapsed when the visitor collapsed it', () => {
    const headers = cookies('__Host-refresh_token=token; console-detail-sidebar-mode=collapse')

    expect(resolveStartupShell('/app/1/workflow', headers)).toBe('detail-collapse')
    expect(resolveStartupShell('/apps', headers)).toBe('main')
  })

  it('outlines nothing for signed-out visitors', () => {
    expect(resolveStartupShell('/apps', cookies('locale=en-US'))).toBeUndefined()
  })
})

it.each(['light', 'dark'])('index.html uses the %s theme colors', (theme) => {
  const html = fs.readFileSync(path.join(webRoot, 'index.html'), 'utf8')
  const tokens = fs.readFileSync(
    path.join(webRoot, `../packages/dify-ui/src/themes/${theme}.css`),
    'utf8',
  )
  const token = (name: string) => new RegExp(`--color-${name}: ([^;]+);`).exec(tokens)?.[1]
  const selector =
    theme === 'dark' ? "\\[data-theme='dark'\\] #app-loading" : '\\n      #app-loading'
  const rule = new RegExp(`${selector} {([^}]*)}`).exec(html)?.[1]

  expect(rule).toContain(`background: ${token('background-body')};`)
  expect(rule).toContain(`--panel: ${token('components-panel-bg')};`)
})
