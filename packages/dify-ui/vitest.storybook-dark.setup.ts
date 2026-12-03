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

type StorybookDecoratorContext = {
  id?: unknown
}

type StorybookDecorator = (storyFn: () => unknown, context: StorybookDecoratorContext) => unknown

type StorybookProjectAnnotations = {
  beforeEach?:
    | Array<(context: StorybookBeforeEachContext) => unknown>
    | ((context: StorybookBeforeEachContext) => unknown)
  decorators?: StorybookDecorator[] | StorybookDecorator
  parameters?: { themes?: { themeOverride?: unknown } }
}

type ThemeSnapshot = {
  attrTheme: string | null
  datasetTheme: string | undefined
  colorScheme: string
  panelBg: string
  textPrimary: string
  resolvedPanelBg: string
  resolvedTextPrimary: string
  bodyBackgroundColor: string
  bodyColor: string
}

const registeredProjectAnnotations = new WeakSet<StorybookProjectAnnotations>()
const authoredStoryGlobalsById = new Map<string, { theme?: unknown }>()
const preRenderThemeByStoryId = new Map<string, ThemeSnapshot>()

function toArray<T>(value: T | T[] | undefined): T[] {
  return Array.isArray(value) ? value : value ? [value] : []
}

function getStoryId(context: StoryTestContext): string | undefined {
  return typeof context.story?.id === 'string' ? context.story.id : undefined
}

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
  const storyId = getStoryId(context)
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

function captureThemeSnapshot(): ThemeSnapshot {
  const rootStyle = getComputedStyle(document.documentElement)
  const bodyStyle = getComputedStyle(document.body)

  return {
    attrTheme: document.documentElement.getAttribute('data-theme'),
    datasetTheme: document.documentElement.dataset.theme,
    colorScheme: rootStyle.colorScheme,
    panelBg: rootStyle.getPropertyValue('--color-components-panel-bg').trim(),
    textPrimary: rootStyle.getPropertyValue('--color-text-primary').trim(),
    resolvedPanelBg: resolveTokenColor('--color-components-panel-bg'),
    resolvedTextPrimary: resolveTokenColor('--color-text-primary'),
    bodyBackgroundColor: bodyStyle.backgroundColor,
    bodyColor: bodyStyle.color,
  }
}

/** Verify the active theme attribute, color scheme, and core surface/text CSS tokens. */
function assertThemeSnapshot(
  snapshot: ThemeSnapshot,
  expectedTheme: ThemeName,
  phase: 'before Story()' | 'after story run',
): void {
  expect(snapshot.attrTheme, `${phase}: data-theme attribute`).toBe(expectedTheme)
  expect(snapshot.datasetTheme, `${phase}: dataset.theme`).toBe(expectedTheme)
  expect(snapshot.colorScheme, `${phase}: root colorScheme`).toBe(expectedTheme)
  expect(snapshot.panelBg, `${phase}: --color-components-panel-bg`).not.toBe('')
  expect(snapshot.textPrimary, `${phase}: --color-text-primary`).not.toBe('')
  expect(snapshot.resolvedPanelBg, `${phase}: resolved --color-components-panel-bg`).not.toBe(
    'rgba(0, 0, 0, 0)',
  )
  expect(snapshot.resolvedTextPrimary, `${phase}: resolved --color-text-primary`).not.toBe(
    'rgba(0, 0, 0, 0)',
  )
  expect(snapshot.resolvedTextPrimary, `${phase}: distinct text and panel colors`).not.toBe(
    snapshot.resolvedPanelBg,
  )
  expect(snapshot.bodyBackgroundColor, `${phase}: body backgroundColor`).toBe(
    snapshot.resolvedPanelBg,
  )
  expect(snapshot.bodyColor, `${phase}: body color`).toBe(snapshot.resolvedTextPrimary)

  if (expectedTheme === 'dark') {
    expect(snapshot.panelBg, `${phase}: dark panel bg token`).not.toBe('#ffffff')
    expect(snapshot.textPrimary, `${phase}: dark text primary token`).not.toBe('#101828')
    expect(snapshot.resolvedPanelBg, `${phase}: dark resolved panel bg`).not.toBe(
      'rgb(255, 255, 255)',
    )
    expect(snapshot.resolvedTextPrimary, `${phase}: dark resolved text primary`).not.toBe(
      'rgb(16, 24, 40)',
    )
  } else {
    expect(snapshot.panelBg, `${phase}: light panel bg token`).toBe('#ffffff')
    expect(snapshot.textPrimary, `${phase}: light text primary token`).toBe('#101828')
    expect(snapshot.resolvedPanelBg, `${phase}: light resolved panel bg`).toBe('rgb(255, 255, 255)')
    expect(snapshot.resolvedTextPrimary, `${phase}: light resolved text primary`).toBe(
      'rgb(16, 24, 40)',
    )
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

  const existingBeforeEach = toArray(projectAnnotations.beforeEach)
  const existingDecorators = toArray(projectAnnotations.decorators)

  projectAnnotations.beforeEach = [
    ...existingBeforeEach,
    (storyContext) => {
      if (typeof storyContext.id === 'string' && storyContext.storyGlobals) {
        authoredStoryGlobalsById.set(storyContext.id, storyContext.storyGlobals)
      }
    },
  ]

  // Prepend so `defaultDecorateStory` keeps this innermost among project decorators:
  // after `.storybook/preview.tsx`'s synchronous theme decorator, and immediately before `Story()`.
  projectAnnotations.decorators = [
    (Story, storyContext) => {
      if (typeof storyContext.id === 'string' && !preRenderThemeByStoryId.has(storyContext.id)) {
        preRenderThemeByStoryId.set(storyContext.id, captureThemeSnapshot())
      }
      return Story()
    },
    ...existingDecorators,
  ]
})

// Clear any previous `data-theme` attribute before each story so this gate fails if
// Storybook's preview stops applying the resolved theme before initial render.
beforeEach(() => {
  document.documentElement.removeAttribute('data-theme')
  authoredStoryGlobalsById.clear()
  preRenderThemeByStoryId.clear()
})

// Run in Vitest `afterEach` after `composedStory.run()` finishes and Storybook removes its
// pause-animations stylesheet, so a failed theme assertion never leaves animations paused for
// subsequent stories in the file. Explicitly capture a failure screenshot because Vitest's
// post-test phase already ran before Vitest `afterEach`.
afterEach(async (context: TestContext) => {
  if (context.task.result?.state !== 'pass') return

  try {
    const storyContext = context as StoryTestContext
    const expectedTheme = resolveExpectedTheme(storyContext)
    const storyId = getStoryId(storyContext)
    const preRenderSnapshot = storyId ? preRenderThemeByStoryId.get(storyId) : undefined

    expect(
      preRenderSnapshot,
      'Expected pre-render theme snapshot to be captured before Story()',
    ).toBeDefined()
    if (preRenderSnapshot) {
      assertThemeSnapshot(preRenderSnapshot, expectedTheme, 'before Story()')
    }
    assertThemeSnapshot(captureThemeSnapshot(), expectedTheme, 'after story run')
  } catch (error) {
    await captureStoryFailureScreenshot(context)
    throw error
  }
})
