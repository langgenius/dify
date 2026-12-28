import type { Result, Rule, RunOptions } from 'axe-core'
import type * as React from 'react'
import type { RenderResult } from 'vitest-browser-react'
import axe from 'axe-core'
import { userEvent } from 'vite-plus/test/browser'
import { cleanup, render } from 'vitest-browser-react'
import { cn } from '../src/cn'

type A11yTheme = 'light' | 'dark'

type A11yCaseContext = {
  theme: A11yTheme
  screen: RenderResult
}

type A11yCaseOptions = {
  render: (theme: A11yTheme) => React.ReactNode
  play?: (context: A11yCaseContext) => Promise<void> | void
  themes?: readonly A11yTheme[]
  className?: string
  /** Axe rule configurations passed to `axe.configure({ rules })` and reset after the check. */
  rules?: Rule[]
}

type A11yScenario = ((theme: A11yTheme) => React.ReactNode) | A11yCaseOptions

const A11Y_THEMES: readonly A11yTheme[] = ['light', 'dark']

const DEFAULT_RUN_OPTIONS: RunOptions = {
  rules: {
    'landmark-one-main': { enabled: false },
    'page-has-heading-one': { enabled: false },
    region: { enabled: false },
  },
}

async function waitForNextFrame(): Promise<void> {
  await new Promise<void>((resolve) => {
    requestAnimationFrame(() => resolve())
  })
}

async function waitForFiniteAnimations(): Promise<void> {
  const finite = document
    .getAnimations()
    .filter((animation) => animation.effect?.getComputedTiming().iterations !== Infinity)
  if (finite.length > 0) {
    await Promise.allSettled(finite.map((animation) => animation.finished))
  }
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
 * Render an isolated component scenario across light and dark themes on the Dify panel surface,
 * optionally run a setup interaction (for example, opening a popup), settle finite CSS transitions,
 * and assert zero axe-core accessibility violations across the document body (including portals).
 *
 * This helper owns the full test document for the duration of the check and restores theme,
 * `color-scheme`, body styles, and axe configuration afterwards.
 */
export async function expectA11yThemes(scenario: A11yScenario): Promise<void> {
  const {
    render: renderContent,
    play,
    themes = A11Y_THEMES,
    className,
    rules,
  } = normalizeA11yCase(scenario)

  const previousTheme = document.documentElement.getAttribute('data-theme')
  const previousColorScheme = document.documentElement.style.colorScheme
  const previousBodyBg = document.body.style.backgroundColor
  const previousBodyColor = document.body.style.color
  const failures: string[] = []

  try {
    document.body.style.backgroundColor = 'var(--color-components-panel-bg)'
    document.body.style.color = 'var(--color-text-primary)'

    if (rules && rules.length > 0) {
      axe.configure({ rules })
    }

    for (const theme of themes) {
      await cleanup()
      await userEvent.pointer({ coords: { x: -1, y: -1 } })
      document.documentElement.setAttribute('data-theme', theme)
      document.documentElement.style.colorScheme = theme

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

      await waitForFiniteAnimations()

      const results = await axe.run(document.body, DEFAULT_RUN_OPTIONS)
      if (results.violations.length > 0) {
        failures.push(formatViolations(theme, results.violations))
      }
    }
  } finally {
    axe.reset()
    try {
      await cleanup()
    } finally {
      document.body.style.backgroundColor = previousBodyBg
      document.body.style.color = previousBodyColor
      document.documentElement.style.colorScheme = previousColorScheme
      restoreThemeAttribute(previousTheme)
    }
  }

  if (failures.length > 0) {
    throw new Error(`Accessibility violations found:\n\n${failures.join('\n\n')}`)
  }
}
