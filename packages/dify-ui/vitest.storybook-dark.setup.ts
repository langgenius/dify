import { setProjectAnnotations } from 'storybook/preview-api'
import { beforeAll, expect } from 'vite-plus/test'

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
function assertDarkThemeApplied() {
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

let darkThemeAnnotations: ReturnType<typeof setProjectAnnotations> | undefined

// Register via Storybook's lifecycle hooks inside `beforeAll` (after `@storybook/addon-vitest`
// initializes `globalThis.globalProjectAnnotations`) so assertions run inside `composedStory.run()`,
// before Vitest finishes the test and captures automatic failure screenshots.
beforeAll(() => {
  if (!globalThis.globalProjectAnnotations) {
    throw new Error(
      'Expected Storybook project annotations to be initialized before vitest.storybook-dark.setup.ts.',
    )
  }

  if (darkThemeAnnotations === globalThis.globalProjectAnnotations) return

  darkThemeAnnotations = setProjectAnnotations([
    globalThis.globalProjectAnnotations,
    {
      beforeEach: () => {
        // Clear any previous attribute before each story so the post-run check proves
        // `withThemeByDataAttribute` itself applied `data-theme="dark"` via `initialGlobals`.
        delete document.documentElement.dataset.theme
      },
      afterEach: () => {
        assertDarkThemeApplied()
      },
    },
  ])
})
