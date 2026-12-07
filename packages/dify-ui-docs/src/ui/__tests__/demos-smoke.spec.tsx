import * as React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { cleanup, render } from 'vitest-browser-react'

type DemoComponent = () => React.ReactNode
type DemoModule = Record<string, unknown>

type DemoEntry = {
  id: string
  Component: DemoComponent
}

type DemoGroup = {
  page: string
  demos: DemoEntry[]
}

const demoModules = import.meta.glob<DemoModule>('../../../content/**/demos/*.tsx', {
  eager: true,
})

function isDemoComponent(name: string, value: unknown): value is DemoComponent {
  return /^[A-Z]/.test(name) && typeof value === 'function'
}

function collectDemoGroups(): { fileCount: number; demoCount: number; groups: DemoGroup[] } {
  const groupsByPage = new Map<string, DemoEntry[]>()
  const entries = Object.entries(demoModules).sort(([left], [right]) => left.localeCompare(right))
  let demoCount = 0

  for (const [modulePath, moduleExports] of entries) {
    const relativePath = modulePath.replace(/^\.\.\/\.\.\/\.\.\/content\//, '')
    const pageKey = relativePath.replace(/\/demos\/[^/]+\.tsx$/, '')
    const components = Object.entries(moduleExports)
      .filter((entry): entry is [string, DemoComponent] => isDemoComponent(entry[0], entry[1]))
      .sort(([left], [right]) => left.localeCompare(right))

    if (components.length === 0) {
      throw new Error(`Expected at least one exported React component in demo "${relativePath}".`)
    }

    const pageDemos = groupsByPage.get(pageKey) ?? []
    for (const [exportName, Component] of components) {
      pageDemos.push({
        id: `${relativePath}#${exportName}`,
        Component,
      })
      demoCount += 1
    }
    groupsByPage.set(pageKey, pageDemos)
  }

  return {
    fileCount: entries.length,
    demoCount,
    groups: Array.from(groupsByPage, ([page, demos]) => ({ page, demos })),
  }
}

const { fileCount, demoCount, groups } = collectDemoGroups()

describe('dify-ui-docs demos smoke test', () => {
  let consoleErrors: unknown[][]
  let uncaughtErrors: string[]
  let unhandledRejections: string[]

  function handleWindowError(event: ErrorEvent) {
    uncaughtErrors.push(event.message || String(event.error))
  }

  function handleUnhandledRejection(event: PromiseRejectionEvent) {
    unhandledRejections.push(String(event.reason))
  }

  beforeEach(() => {
    consoleErrors = []
    uncaughtErrors = []
    unhandledRejections = []
    vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
      consoleErrors.push(args)
    })
    window.addEventListener('error', handleWindowError)
    window.addEventListener('unhandledrejection', handleUnhandledRejection)
  })

  afterEach(async () => {
    window.removeEventListener('error', handleWindowError)
    window.removeEventListener('unhandledrejection', handleUnhandledRejection)
    await cleanup()
    vi.restoreAllMocks()
  })

  it('discovers demo modules and exported components under content/**/demos/*.tsx', () => {
    expect(fileCount).toBeGreaterThan(0)
    expect(demoCount).toBeGreaterThanOrEqual(fileCount)
  })

  it.each(groups)(
    'mounts all $demos.length demo(s) for $page without runtime or React errors',
    async ({ demos }) => {
      for (const { id, Component } of demos) {
        const screen = await render(
          <div data-docs-demo="">
            <Component />
          </div>,
        )

        const demoHost = screen.container.firstElementChild
        expect(
          demoHost?.innerHTML.trim().length ?? 0,
          `Expected demo "${id}" to render non-empty markup.`,
        ).toBeGreaterThan(0)

        await cleanup()

        expect(uncaughtErrors, `Uncaught window errors while mounting "${id}"`).toEqual([])
        expect(unhandledRejections, `Unhandled rejections while mounting "${id}"`).toEqual([])
        expect(consoleErrors, `console.error calls while mounting "${id}"`).toEqual([])
      }
    },
  )
})
