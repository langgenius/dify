import { afterEach, beforeEach, expect } from 'vitest'
import { captureStoryFailureScreenshot } from './vitest.storybook-screenshot'

function resolveTokenColor(tokenName: string): string {
  const probe = document.createElement('div')
  probe.setAttribute('aria-hidden', 'true')
  probe.style.display = 'none'
  // Resolve via `backgroundColor` (non-inherited, initial `rgba(0, 0, 0, 0)`) so an
  // undefined or invalid token cannot silently fall back to `document.body`'s `color`.
  probe.style.backgroundColor = `var(${tokenName})`
  document.body.append(probe)

  try {
    return getComputedStyle(probe).backgroundColor
  } finally {
    probe.remove()
  }
}

/** Verify the dark theme attribute, color scheme, and core surface/text CSS tokens. */
function assertDarkThemeApplied(): void {
  expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
  expect(document.documentElement.dataset.theme).toBe('dark')

  const rootStyle = getComputedStyle(document.documentElement)
  const bodyStyle = getComputedStyle(document.body)
  const panelBg = rootStyle.getPropertyValue('--color-components-panel-bg').trim()
  const textPrimary = rootStyle.getPropertyValue('--color-text-primary').trim()
  const resolvedPanelBg = resolveTokenColor('--color-components-panel-bg')
  const resolvedTextPrimary = resolveTokenColor('--color-text-primary')

  expect(rootStyle.colorScheme).toBe('dark')
  expect(panelBg).not.toBe('')
  expect(panelBg).not.toBe('#ffffff')
  expect(textPrimary).not.toBe('')
  expect(textPrimary).not.toBe('#101828')
  expect(resolvedPanelBg).not.toBe('rgba(0, 0, 0, 0)')
  expect(resolvedPanelBg).not.toBe('rgb(255, 255, 255)')
  expect(resolvedTextPrimary).not.toBe('rgba(0, 0, 0, 0)')
  expect(resolvedTextPrimary).not.toBe('rgb(16, 24, 40)')
  expect(resolvedTextPrimary).not.toBe(resolvedPanelBg)
  expect(bodyStyle.backgroundColor).toBe(resolvedPanelBg)
  expect(bodyStyle.color).toBe(resolvedTextPrimary)
}

// Clear any previous attribute before each story so the post-run check proves
// `withThemeByDataAttribute` itself applied `data-theme="dark"` via `initialGlobals`.
beforeEach(() => {
  delete document.documentElement.dataset.theme
})

// Run in Vitest `afterEach` after `composedStory.run()` finishes and Storybook removes its
// pause-animations stylesheet, so a failed theme assertion never leaves animations paused for
// subsequent stories in the file. Explicitly capture a failure screenshot because Vitest's
// post-test phase already ran before Vitest `afterEach`.
afterEach(async (context) => {
  if (context.task.result?.state !== 'pass') return

  try {
    assertDarkThemeApplied()
  } catch (error) {
    await captureStoryFailureScreenshot(context)
    throw error
  }
})
