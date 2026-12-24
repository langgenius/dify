import { page, server, userEvent } from 'vite-plus/test/browser'
import './vitest.visual.css'

document.documentElement.dataset.theme = 'light'

;(
  globalThis as typeof globalThis & {
    BASE_UI_ANIMATIONS_DISABLED: boolean
  }
).BASE_UI_ANIMATIONS_DISABLED = true

// Tests in one file share a page, so theme, viewport, pointer position, and font loading
// must be normalized before each visual regression test runs.
beforeEach(async () => {
  document.documentElement.dataset.theme = 'light'
  const { width, height } = server.config.browser.viewport
  await page.viewport(width, height)
  // Move outside the test viewport without waiting for body hover actionability.
  await userEvent.pointer({ coords: { x: -1, y: -1 } })
  if (typeof document.fonts?.load === 'function') {
    await document.fonts.load('400 14px "Inter Variable"')
    await document.fonts.ready
  }
})
