import type { TestContext } from 'vitest'
import { afterEach, beforeAll, beforeEach, expect } from 'vitest'
import { captureStoryFailureScreenshot } from './vitest.storybook-screenshot'

type ThemeName = 'light' | 'dark'

type StoryTestContext = {
  story?: {
    id?: unknown
    parameters?: { themes?: { themeOverride?: unknown } }
  }
}

type StorybookBeforeEachContext = {
  id?: unknown
  storyGlobals?: { theme?: unknown }
}

type StorybookProjectAnnotations = {
  beforeEach?:
    | Array<(context: StorybookBeforeEachContext) => unknown>
    | ((context: StorybookBeforeEachContext) => unknown)
  parameters?: { themes?: { themeOverride?: unknown } }
}

const registeredProjectAnnotations = new WeakSet<StorybookProjectAnnotations>()
const authoredStoryGlobalsById = new Map<string, { theme?: unknown }>()

function getGlobalProjectAnnotations(): StorybookProjectAnnotations | undefined {
  return Reflect.get(globalThis, 'globalProjectAnnotations') as
    | StorybookProjectAnnotations
    | undefined
}

function isThemeName(value: unknown): value is ThemeName {
  return value === 'light' || value === 'dark'
}

function resolveExpectedTheme(context: StoryTestContext): ThemeName {
  const projectThemeOverride = getGlobalProjectAnnotations()?.parameters?.themes?.themeOverride
  const themeOverride = context.story?.parameters?.themes?.themeOverride
  if (themeOverride !== projectThemeOverride && isThemeName(themeOverride)) {
    return themeOverride
  }

  // `context.story.globals` merges project-level `initialGlobals`; read `storyGlobals` captured
  // from Storybook's `beforeEach` context instead so only authored component/story overrides apply.
  const storyId = typeof context.story?.id === 'string' ? context.story.id : undefined
  const authoredTheme = storyId ? authoredStoryGlobalsById.get(storyId)?.theme : undefined
  if (isThemeName(authoredTheme)) return authoredTheme

  return 'dark'
}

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

/** Verify the active theme attribute, color scheme, and core surface/text CSS tokens. */
function assertThemeApplied(expectedTheme: ThemeName): void {
  expect(document.documentElement.getAttribute('data-theme')).toBe(expectedTheme)
  expect(document.documentElement.dataset.theme).toBe(expectedTheme)

  const rootStyle = getComputedStyle(document.documentElement)
  const bodyStyle = getComputedStyle(document.body)
  const panelBg = rootStyle.getPropertyValue('--color-components-panel-bg').trim()
  const textPrimary = rootStyle.getPropertyValue('--color-text-primary').trim()
  const resolvedPanelBg = resolveTokenColor('--color-components-panel-bg')
  const resolvedTextPrimary = resolveTokenColor('--color-text-primary')

  expect(rootStyle.colorScheme).toBe(expectedTheme)
  expect(panelBg).not.toBe('')
  expect(textPrimary).not.toBe('')
  expect(resolvedPanelBg).not.toBe('rgba(0, 0, 0, 0)')
  expect(resolvedTextPrimary).not.toBe('rgba(0, 0, 0, 0)')
  expect(resolvedTextPrimary).not.toBe(resolvedPanelBg)
  expect(bodyStyle.backgroundColor).toBe(resolvedPanelBg)
  expect(bodyStyle.color).toBe(resolvedTextPrimary)

  if (expectedTheme === 'dark') {
    expect(panelBg).not.toBe('#ffffff')
    expect(textPrimary).not.toBe('#101828')
    expect(resolvedPanelBg).not.toBe('rgb(255, 255, 255)')
    expect(resolvedTextPrimary).not.toBe('rgb(16, 24, 40)')
  } else {
    expect(panelBg).toBe('#ffffff')
    expect(textPrimary).toBe('#101828')
    expect(resolvedPanelBg).toBe('rgb(255, 255, 255)')
    expect(resolvedTextPrimary).toBe('rgb(16, 24, 40)')
  }
}

beforeAll(() => {
  const projectAnnotations = getGlobalProjectAnnotations()
  if (!projectAnnotations) {
    throw new Error(
      'Expected Storybook project annotations to be initialized before vitest.storybook-dark.setup.ts.',
    )
  }

  if (registeredProjectAnnotations.has(projectAnnotations)) return
  registeredProjectAnnotations.add(projectAnnotations)

  const existingBeforeEach = Array.isArray(projectAnnotations.beforeEach)
    ? projectAnnotations.beforeEach
    : projectAnnotations.beforeEach
      ? [projectAnnotations.beforeEach]
      : []

  projectAnnotations.beforeEach = [
    ...existingBeforeEach,
    (storyContext) => {
      if (typeof storyContext.id === 'string' && storyContext.storyGlobals) {
        authoredStoryGlobalsById.set(storyContext.id, storyContext.storyGlobals)
      }
    },
  ]
})

// Initialize dark mode before each story runs so initial renders, loaders, and layout effects
// observe dark CSS tokens immediately instead of starting with a missing `data-theme` attribute.
document.documentElement.dataset.theme = 'dark'

beforeEach(() => {
  document.documentElement.dataset.theme = 'dark'
  authoredStoryGlobalsById.clear()
})

// Run in Vitest `afterEach` after `composedStory.run()` finishes and Storybook removes its
// pause-animations stylesheet, so a failed theme assertion never leaves animations paused for
// subsequent stories in the file. Explicitly capture a failure screenshot because Vitest's
// post-test phase already ran before Vitest `afterEach`.
afterEach(async (context: TestContext) => {
  if (context.task.result?.state !== 'pass') return

  try {
    assertThemeApplied(resolveExpectedTheme(context as StoryTestContext))
  } catch (error) {
    await captureStoryFailureScreenshot(context)
    throw error
  }
})
