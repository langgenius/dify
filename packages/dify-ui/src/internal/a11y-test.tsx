import type { Result, Rule, RunOptions } from 'axe-core'
import type * as React from 'react'
import type { RenderResult } from 'vitest-browser-react'
import axe from 'axe-core'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { cleanup, render } from 'vitest-browser-react'
import { cn } from '../cn'

export type A11yTheme = 'light' | 'dark'

type A11yCaseContext = {
  theme: A11yTheme
  screen: RenderResult
}

export type A11yCaseOptions = {
  render: (theme: A11yTheme) => React.ReactNode
  play?: (context: A11yCaseContext) => Promise<void> | void
  themes?: readonly A11yTheme[]
  className?: string
  /** Axe rule configurations passed to `axe.configure({ rules })` and reset after the check. */
  rules?: Rule[]
  /** Additional options forwarded to `axe.run`. */
  runOptions?: RunOptions
}

type A11yScenario = ((theme: A11yTheme) => React.ReactNode) | A11yCaseOptions

const A11Y_THEMES: readonly A11yTheme[] = ['light', 'dark']

const DEFAULT_DISABLED_PAGE_RULES: NonNullable<RunOptions['rules']> = {
  'landmark-one-main': { enabled: false },
  'page-has-heading-one': { enabled: false },
  region: { enabled: false },
}

async function waitForNextFrame(): Promise<void> {
  await new Promise<void>((resolve) => {
    requestAnimationFrame(() => resolve())
  })
}

function restoreThemeAttribute(previousTheme: string | null): void {
  if (previousTheme === null) {
    document.documentElement.removeAttribute('data-theme')
    return
  }
  document.documentElement.setAttribute('data-theme', previousTheme)
}

function formatViolations(theme: A11yTheme, violations: Result[]): string {
  return violations
    .map((violation) => {
      const nodes = violation.nodes
        .map((node) => `  - ${node.target.join(' > ')}: ${node.failureSummary ?? node.html}`)
        .join('\n')
      return `[${theme}] ${violation.id} (${violation.impact ?? 'unknown'}): ${violation.help}\n${nodes}`
    })
    .join('\n\n')
}

function normalizeA11yCase(scenario: A11yScenario): A11yCaseOptions {
  if (typeof scenario === 'function') {
    return { render: scenario }
  }
  return scenario
}

/**
 * Render a component scenario across light and dark themes on the Dify panel surface,
 * optionally run a setup interaction (for example, opening a popup), and assert zero
 * axe-core accessibility violations (including color contrast).
 */
export async function expectA11yThemes(scenario: A11yScenario): Promise<void> {
  const {
    render: renderContent,
    play,
    themes = A11Y_THEMES,
    className,
    rules,
    runOptions,
  } = normalizeA11yCase(scenario)

  const previousTheme = document.documentElement.getAttribute('data-theme')
  const previousBodyBg = document.body.style.backgroundColor
  const previousBodyColor = document.body.style.color

  try {
    document.body.style.backgroundColor = 'var(--color-components-panel-bg)'
    document.body.style.color = 'var(--color-text-primary)'

    if (rules && rules.length > 0) {
      axe.configure({ rules })
    }

    const mergedRunOptions: RunOptions = {
      ...runOptions,
      rules: {
        ...DEFAULT_DISABLED_PAGE_RULES,
        ...runOptions?.rules,
      },
    }

    for (const theme of themes) {
      await cleanup()
      await userEvent.pointer({ coords: { x: -1, y: -1 } })
      document.documentElement.setAttribute('data-theme', theme)

      const screen = await render(
        <div className={cn('min-h-16 bg-components-panel-bg p-4 text-text-primary', className)}>
          {renderContent(theme)}
        </div>,
      )

      await waitForNextFrame()

      if (play) {
        await play({ theme, screen })
        await waitForNextFrame()
      }

      const results = await axe.run(document.body, mergedRunOptions)
      expect(formatViolations(theme, results.violations)).toBe('')
    }
  } finally {
    axe.reset()
    await cleanup()
    document.body.style.backgroundColor = previousBodyBg
    document.body.style.color = previousBodyColor
    restoreThemeAttribute(previousTheme)
  }
}

/**
 * Declare a light/dark axe-core accessibility test suite mirroring `describeVisual`.
 */
export function describeA11y(name: string, scenarios: Record<string, A11yScenario>): void {
  describe(name, () => {
    for (const [scenarioName, scenario] of Object.entries(scenarios)) {
      it(scenarioName, async () => {
        await expectA11yThemes(scenario)
      })
    }
  })
}
