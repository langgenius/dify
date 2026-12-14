import type * as React from 'react'
import type { Locator, ScreenshotMatcherOptions } from 'vite-plus/test/browser'
import type { RenderResult } from 'vitest-browser-react'
import { describe, expect, it, onTestFinished } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { cleanup, render } from 'vitest-browser-react'
import { cn } from '../src/cn'

export type VisualTheme = 'light' | 'dark'

type VisualTarget = 'canvas' | 'page'
type VisualComparatorOptions = ScreenshotMatcherOptions<'pixelmatch'>['comparatorOptions']
type VisualScreenshotOptions = ScreenshotMatcherOptions<'pixelmatch'>['screenshotOptions']

type VisualCaseContext = {
  theme: VisualTheme
  canvas: Locator
  screen: RenderResult
}

export type VisualCaptureContext = VisualCaseContext & {
  screenshotName: string
  target: VisualTarget
  comparatorOptions?: VisualComparatorOptions
  screenshotOptions?: VisualScreenshotOptions
}

type VisualRenderFn = (theme: VisualTheme) => React.ReactNode

export type VisualCaseOptions = {
  render: VisualRenderFn
  name?: string
  width?: number | 'auto'
  height?: number
  padding?: number
  className?: string
  target?: VisualTarget
  comparatorOptions?: VisualComparatorOptions
  screenshotOptions?: VisualScreenshotOptions
  play?: (context: VisualCaseContext) => Promise<void> | void
  themes?: readonly VisualTheme[]
  capture?: (context: VisualCaptureContext) => Promise<void> | void
}

type VisualScenario = VisualRenderFn | VisualCaseOptions

type VisualMatrixOptions = Omit<VisualCaseOptions, 'render' | 'name'>

const VISUAL_THEMES: readonly VisualTheme[] = ['light', 'dark']
const DEFAULT_CANVAS_WIDTH = 640
const DEFAULT_CANVAS_PADDING = 24
const FNV_OFFSET_BASIS = 0x811c9dc5
const FNV_PRIME = 0x01000193
const textEncoder = new TextEncoder()
const captureCountsByTest = new Map<string, Map<string, number>>()

function hashScreenshotName(value: string): string {
  // Hash the raw unsanitized name so distinct inputs (e.g. spaces vs hyphens) do not collide
  // after Vitest normalizes screenshot filenames.
  let hash = FNV_OFFSET_BASIS
  for (const byte of textEncoder.encode(value)) {
    hash ^= byte
    hash = Math.imul(hash, FNV_PRIME)
  }
  return (hash >>> 0).toString(16).padStart(8, '0')
}

function getTestCaptureCounts(testKey: string): Map<string, number> {
  const existing = captureCountsByTest.get(testKey)
  if (existing) {
    return existing
  }

  const counts = new Map<string, number>()
  captureCountsByTest.set(testKey, counts)
  onTestFinished(() => {
    if (captureCountsByTest.get(testKey) === counts) {
      captureCountsByTest.delete(testKey)
    }
  })
  return counts
}

function resolveScreenshotBaseName(explicitName?: string): string {
  const currentTestName = expect.getState().currentTestName
  const rawBaseName = explicitName || currentTestName || 'snapshot'
  const hash = hashScreenshotName(rawBaseName)
  const testCounts = getTestCaptureCounts(currentTestName ?? '')
  const captureIndex = (testCounts.get(rawBaseName) ?? 0) + 1
  testCounts.set(rawBaseName, captureIndex)
  const captureSuffix = captureIndex === 1 ? '' : `-${captureIndex}`
  return `${rawBaseName}-${hash}${captureSuffix}`
}

function mergeOptionalRecord<T extends Record<string, unknown>>(
  base?: T,
  override?: T,
): T | undefined {
  if (!base && !override) {
    return undefined
  }
  return { ...base, ...override } as T
}

function normalizeVisualCase(
  scenario: VisualScenario,
  defaults?: VisualMatrixOptions & { name?: string },
): VisualCaseOptions {
  if (typeof scenario === 'function') {
    return { ...defaults, render: scenario }
  }
  const mergedClassName = cn(defaults?.className, scenario.className)
  return {
    ...defaults,
    ...scenario,
    className: mergedClassName || undefined,
    comparatorOptions: mergeOptionalRecord(defaults?.comparatorOptions, scenario.comparatorOptions),
    screenshotOptions: mergeOptionalRecord(defaults?.screenshotOptions, scenario.screenshotOptions),
  }
}

async function waitForNextFrame(): Promise<void> {
  await new Promise<void>((resolve) => {
    requestAnimationFrame(() => resolve())
  })
}

async function waitForVisualReady(): Promise<void> {
  const fonts: FontFaceSet | undefined = document.fonts
  if (fonts) {
    await fonts.ready
  }
  await waitForNextFrame()
  await waitForNextFrame()
}

function restoreThemeAttribute(previousTheme: string | null): void {
  if (previousTheme === null) {
    document.documentElement.removeAttribute('data-theme')
    return
  }
  document.documentElement.setAttribute('data-theme', previousTheme)
}

function VisualCanvas({
  width = DEFAULT_CANVAS_WIDTH,
  height,
  padding = DEFAULT_CANVAS_PADDING,
  className,
  children,
}: {
  width?: number | 'auto'
  height?: number
  padding?: number
  className?: string
  children: React.ReactNode
}) {
  return (
    <div
      className={cn('box-border bg-components-panel-bg text-text-primary', className)}
      style={{
        width: width === 'auto' ? 'fit-content' : `${width}px`,
        minHeight: height === undefined ? undefined : `${height}px`,
        padding: `${padding}px`,
      }}
    >
      {children}
    </div>
  )
}

async function captureDefaultScreenshot({
  canvas,
  screenshotName,
  target,
  comparatorOptions,
  screenshotOptions,
}: VisualCaptureContext): Promise<void> {
  const matcherOptions: ScreenshotMatcherOptions<'pixelmatch'> | undefined =
    comparatorOptions || screenshotOptions
      ? {
          ...(comparatorOptions ? { comparatorOptions } : {}),
          ...(screenshotOptions ? { screenshotOptions } : {}),
        }
      : undefined

  if (target === 'page') {
    await (matcherOptions
      ? expect(page).toMatchScreenshot(screenshotName, matcherOptions)
      : expect(page).toMatchScreenshot(screenshotName))
    return
  }
  if (matcherOptions) {
    await expect.element(canvas).toMatchScreenshot(screenshotName, matcherOptions)
    return
  }
  await expect.element(canvas).toMatchScreenshot(screenshotName)
}

/**
 * Render a visual scenario across light and dark themes, wait for fonts and layout frames to
 * settle, optionally run an interaction step, and capture or assert each theme screenshot.
 */
export async function expectVisualThemes(
  scenario: VisualScenario,
  options?: VisualMatrixOptions & { name?: string },
): Promise<void> {
  const {
    render: renderContent,
    name,
    width,
    height,
    padding,
    className,
    target = 'canvas',
    comparatorOptions,
    screenshotOptions,
    play,
    themes = VISUAL_THEMES,
    capture = captureDefaultScreenshot,
  } = normalizeVisualCase(scenario, options)

  const baseName = resolveScreenshotBaseName(name)
  const previousTheme = document.documentElement.getAttribute('data-theme')

  try {
    for (const theme of themes) {
      // Clean up any prior theme render and pointer state before setting the new theme synchronously.
      await cleanup()
      await userEvent.pointer({ coords: { x: -1, y: -1 } })
      document.documentElement.setAttribute('data-theme', theme)

      const screen = await render(
        <VisualCanvas width={width} height={height} padding={padding} className={className}>
          {renderContent(theme)}
        </VisualCanvas>,
      )

      const canvasElement = screen.container.firstElementChild
      if (!(canvasElement instanceof HTMLElement)) {
        throw new TypeError('Expected visual test canvas element to mount.')
      }
      const canvas = page.elementLocator(canvasElement)

      await waitForVisualReady()
      if (play) {
        await play({ theme, canvas, screen })
        await waitForVisualReady()
      }

      await capture({
        theme,
        canvas,
        screen,
        screenshotName: `${baseName}-${theme}`,
        target,
        ...(comparatorOptions ? { comparatorOptions } : {}),
        ...(screenshotOptions ? { screenshotOptions } : {}),
      })

      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur()
      }
    }
  } finally {
    await cleanup()
    restoreThemeAttribute(previousTheme)
  }
}

/**
 * Declare a TkDodo-style visual regression matrix that automatically generates light and dark
 * screenshot tests for each scenario entry.
 */
export function describeVisual(
  name: string,
  scenarios: Record<string, VisualScenario>,
  defaults?: VisualMatrixOptions,
): void {
  describe(name, () => {
    for (const [scenarioName, scenario] of Object.entries(scenarios)) {
      it(scenarioName, async () => {
        await expectVisualThemes(scenario, defaults)
      })
    }
  })
}
