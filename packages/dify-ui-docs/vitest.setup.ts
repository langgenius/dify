import { beforeEach } from 'vite-plus/test'
import { page, server, userEvent } from 'vite-plus/test/browser'
import './src/styles/app.css'

document.documentElement.dataset.theme = 'light'

Object.assign(globalThis, { BASE_UI_ANIMATIONS_DISABLED: true })

beforeEach(async () => {
  const { width, height } = server.config.browser.viewport
  await page.viewport(width, height)
  await userEvent.pointer({ coords: { x: -1, y: -1 } })
})
