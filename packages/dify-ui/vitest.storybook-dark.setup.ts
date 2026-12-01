import { afterEach, beforeEach, expect } from 'vite-plus/test'

// Clear any previous attribute before each story so the post-run check proves
// `withThemeByDataAttribute` itself applied `data-theme="dark"` via `initialGlobals`.
beforeEach(() => {
  delete document.documentElement.dataset.theme
})

afterEach((context) => {
  if (context.task.result?.state === 'skip') return

  expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
  expect(document.documentElement.dataset.theme).toBe('dark')

  const rootStyle = getComputedStyle(document.documentElement)
  const bodyStyle = getComputedStyle(document.body)
  const panelBg = rootStyle.getPropertyValue('--color-components-panel-bg').trim()
  const textPrimary = rootStyle.getPropertyValue('--color-text-primary').trim()

  expect(rootStyle.colorScheme).toBe('dark')
  expect(panelBg).not.toBe('')
  expect(panelBg).not.toBe('#ffffff')
  expect(textPrimary).not.toBe('')
  expect(textPrimary).not.toBe('#101828')
  expect(bodyStyle.backgroundColor).not.toBe('rgba(0, 0, 0, 0)')
  expect(bodyStyle.backgroundColor).not.toBe('rgb(255, 255, 255)')
  expect(bodyStyle.color).not.toBe('rgb(16, 24, 40)')
})
