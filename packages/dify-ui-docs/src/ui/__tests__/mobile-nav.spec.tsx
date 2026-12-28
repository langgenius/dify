import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from '@tanstack/react-router'
import axe from 'axe-core'
import { createSearchAPI } from 'fumadocs-core/search/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { npmPackage, packageVersion } from '../../site/links'
import { DocsShell } from '../layout'

const searchApi = createSearchAPI('advanced', {
  language: 'english',
  indexes: [
    {
      id: '/components/button',
      url: '/components/button',
      title: 'Button',
      breadcrumbs: ['Dify UI', 'Components'],
      description: 'A button triggers an action.',
      structuredData: { headings: [], contents: [] },
    },
    {
      id: '/components/dialog',
      url: '/components/dialog',
      title: 'Dialog',
      breadcrumbs: ['Dify UI', 'Components'],
      description: 'A modal surface for a focused task.',
      structuredData: {
        headings: [{ id: 'scrolling-body', content: 'Scrolling body' }],
        contents: [
          {
            heading: 'scrolling-body',
            content: 'The body scrolls between the header and the footer.',
          },
        ],
      },
    },
  ],
})

async function renderMobileShell(initialPath = '/components/drawer') {
  const rootRoute = createRootRoute({
    component: () => (
      <div id="app" className="h-dvh overflow-y-auto">
        <DocsShell>
          <Outlet />
        </DocsShell>
      </div>
    ),
  })
  const pageRoute = createRoute({
    getParentRoute: () => rootRoute,
    path: '/$section/$slug',
    component: function Page() {
      const { slug } = pageRoute.useParams()
      return (
        <main id="main">
          <h1 tabIndex={-1}>{slug}</h1>
        </main>
      )
    },
  })
  const router = createRouter({
    routeTree: rootRoute.addChildren([pageRoute]),
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  })
  await router.load()
  const screen = await render(<RouterProvider router={router} />)
  return { screen, router }
}

const trigger = () => page.getByRole('button', { name: 'Open navigation' })
const sheet = () => page.getByRole('dialog', { name: 'Dify UI navigation' })
const navigation = () => page.getByRole('navigation', { name: 'Documentation' })
const searchInput = () => page.getByRole('combobox', { name: 'Search documentation' })

async function openSheet() {
  await userEvent.click(trigger())
  await expect.element(sheet()).toBeVisible()
  await expect.element(navigation()).toBeVisible()
}

async function expectHighlighted(option: ReturnType<typeof page.getByRole>) {
  await expect.element(option).toBeVisible()
  await expect.element(searchInput()).toHaveAttribute('aria-activedescendant', option.element().id)
}

async function expectNoAxeViolations(element: Element) {
  const results = await axe.run(element)
  expect(results.violations.map((violation) => violation.id)).toEqual([])
}

describe('MobileNav bottom sheet', () => {
  beforeEach(async () => {
    await page.viewport(390, 844)
    const exported = await searchApi.export()
    const realFetch = globalThis.fetch
    vi.spyOn(globalThis, 'fetch').mockImplementation((request, init) =>
      (request instanceof Request ? request.url : request.toString()).endsWith('/search-index.json')
        ? Promise.resolve(Response.json(exported))
        : realFetch(request, init),
    )
  })

  afterEach(() => {
    vi.restoreAllMocks()
    localStorage.removeItem('dify-ui-docs-theme')
    document.documentElement.dataset.theme = 'light'
    document.documentElement.style.colorScheme = 'light'
  })

  it('shows only the wordmark and the navigation trigger, with the trigger at the end of the header row', async () => {
    await renderMobileShell()

    const header = page.getByRole('banner')
    expect(header.getByRole('link').elements()).toEqual([
      header.getByRole('link', { name: 'Dify UI home' }).element(),
    ])
    expect(header.getByRole('button').elements()).toEqual([trigger().element()])

    const row = header.element().firstElementChild!
    const rowEnd =
      row.getBoundingClientRect().right - Number.parseFloat(getComputedStyle(row).paddingRight)
    const logoRect = header
      .getByRole('link', { name: 'Dify UI home' })
      .element()
      .getBoundingClientRect()
    const triggerRect = trigger().element().getBoundingClientRect()
    expect(triggerRect.left).toBeGreaterThan(logoRect.right)
    expect(triggerRect.right).toBeCloseTo(rowEnd, 0)
  })

  it('opens at the peek stop with the current page in view, reveals the close button on focus, and returns focus on Escape', async () => {
    await renderMobileShell()
    const triggerElement = trigger().element()

    await openSheet()
    expect(triggerElement).toHaveAttribute('aria-expanded', 'true')

    await expect
      .poll(
        () => document.documentElement.clientHeight - sheet().element().getBoundingClientRect().top,
      )
      .toBeGreaterThanOrEqual(450)
    expect(
      document.documentElement.clientHeight - sheet().element().getBoundingClientRect().top,
    ).toBeLessThanOrEqual(510)

    const current = navigation().getByRole('link', { name: 'Drawer', exact: true })
    await expect.element(current).toHaveAttribute('aria-current', 'page')
    await expect.element(current).toBeInViewport()

    const closeButton = page.getByRole('button', { name: 'Close navigation' })
    expect(closeButton.element().getBoundingClientRect().width).toBeLessThanOrEqual(1)
    await userEvent.tab()
    await expect.element(closeButton).toHaveFocus()
    expect(closeButton.element().getBoundingClientRect().width).toBeGreaterThan(40)

    for (const theme of ['light', 'dark'] as const) {
      document.documentElement.dataset.theme = theme
      document.documentElement.style.colorScheme = theme
      await expectNoAxeViolations(sheet().element())
    }

    await userEvent.keyboard('{Escape}')
    await expect.element(sheet()).not.toBeInTheDocument()
    await expect.element(trigger()).toHaveFocus()
  })

  it('expands to search, swaps the navigation for results and restores it when the query is cleared', async () => {
    const { router } = await renderMobileShell()
    await openSheet()

    await userEvent.click(searchInput())
    await expect.element(searchInput()).toHaveFocus()
    await expect.poll(() => sheet().element().getBoundingClientRect().top).toBeLessThanOrEqual(72)

    await userEvent.keyboard('dialog')
    await expect.element(navigation()).not.toBeInTheDocument()
    await expectHighlighted(page.getByRole('option', { name: /^Dialog/ }))
    await expect.element(page.getByText('1 result', { exact: true })).toBeInTheDocument()
    await expectNoAxeViolations(sheet().element())

    await userEvent.click(page.getByRole('button', { name: 'Clear search' }))
    await expect.element(searchInput()).toHaveValue('')
    await expect.element(searchInput()).toHaveFocus()
    await expect.element(navigation()).toBeVisible()

    await userEvent.keyboard('zzqxv')
    await expect.element(page.getByText('No results for “zzqxv”').first()).toBeVisible()
    await expect.element(page.getByRole('option')).not.toBeInTheDocument()
    await userEvent.keyboard('{Enter}{ArrowDown}{Enter}')
    await expect.element(searchInput()).toHaveFocus()
    expect(router.state.location.pathname).toBe('/components/drawer')
    await expectNoAxeViolations(sheet().element())

    await userEvent.click(page.getByRole('button', { name: 'Clear search' }).last())
    await expect.element(searchInput()).toHaveFocus()
    await expect.element(navigation()).toBeVisible()
  })

  it('leaves the search input unfocused when the field is pressed beside it, so the sheet can be dragged', async () => {
    await renderMobileShell()
    await openSheet()
    const visibleHeight = () =>
      document.documentElement.clientHeight - sheet().element().getBoundingClientRect().top
    await expect.poll(visibleHeight).toBeCloseTo(480, 0)
    await expect.element(searchInput()).not.toHaveFocus()

    const field = sheet().getByRole('group').filter({ has: searchInput() })
    await userEvent.click(field, { position: { x: 16, y: 22 } })
    await expect.element(searchInput()).not.toHaveFocus()
    expect(visibleHeight()).toBeCloseTo(480, 0)
  })

  it('opens a heading result in a new tab with the modifier key and navigates on Enter', async () => {
    const { router } = await renderMobileShell()
    await openSheet()
    await userEvent.click(searchInput())
    await expect.element(searchInput()).toHaveFocus()

    await userEvent.keyboard('scrolling')
    const heading = page.getByRole('option', { name: /Scrolling body/ })
    await expect.element(heading).toBeVisible()
    await userEvent.keyboard('{ArrowDown}')
    await expectHighlighted(heading)
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await userEvent.keyboard('{ControlOrMeta>}{Enter}{/ControlOrMeta}')
    expect(open).toHaveBeenCalledWith('/components/dialog#scrolling-body', '_blank', 'noopener')
    expect(router.state.location.pathname).toBe('/components/drawer')

    await userEvent.clear(searchInput())
    await userEvent.keyboard('dialog')
    await expectHighlighted(page.getByRole('option', { name: /^Dialog/ }))
    await userEvent.keyboard('{Enter}')
    await expect.element(sheet()).not.toBeInTheDocument()
    await expect.poll(() => router.state.location.pathname).toBe('/components/dialog')
    await expect.element(page.getByRole('heading', { level: 1, name: 'dialog' })).toHaveFocus()
  })

  it('returns focus to the trigger for the current page or the close button, and to the new h1 after navigating', async () => {
    const { router } = await renderMobileShell()

    await openSheet()
    await userEvent.click(navigation().getByRole('link', { name: 'Drawer', exact: true }))
    await expect.element(sheet()).not.toBeInTheDocument()
    await expect.element(trigger()).toHaveFocus()

    await openSheet()
    await userEvent.tab()
    await expect.element(page.getByRole('button', { name: 'Close navigation' })).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await expect.element(sheet()).not.toBeInTheDocument()
    await expect.element(trigger()).toHaveFocus()

    await openSheet()
    await userEvent.click(navigation().getByRole('link', { name: 'Dialog', exact: true }))
    await expect.element(sheet()).not.toBeInTheDocument()
    await expect.poll(() => router.state.location.pathname).toBe('/components/dialog')
    await expect.element(page.getByRole('heading', { level: 1, name: 'dialog' })).toHaveFocus()
  })

  it('toggles the site theme from the footer and links to the GitHub repository and npm package', async () => {
    await renderMobileShell()
    await openSheet()

    await expect.element(sheet().getByRole('link', { name: 'GitHub repository' })).toBeVisible()
    const npmLink = sheet().getByRole('link', { name: `npm ${packageVersion} package` })
    await expect.element(npmLink).toBeVisible()
    await expect.element(npmLink).toHaveAttribute('href', npmPackage)
    expect(npmLink.element().textContent).toContain(packageVersion)
    expect(document.documentElement.dataset.theme).toBe('light')

    await userEvent.click(sheet().getByRole('button', { name: 'Switch to Dark theme' }))
    await expect.poll(() => document.documentElement.dataset.theme).toBe('dark')

    await userEvent.click(sheet().getByRole('button', { name: 'Switch to Light theme' }))
    await expect.poll(() => document.documentElement.dataset.theme).toBe('light')
  })

  it('centers the sheet on tablets, fills short landscape viewports and closes at the desktop breakpoint', async () => {
    await page.viewport(768, 1024)
    await renderMobileShell('/components/tooltip')
    const header = page.getByRole('banner').element()
    await openSheet()

    const viewportRect = header.getBoundingClientRect()
    const sheetRect = sheet().element().getBoundingClientRect()
    expect(sheetRect.width).toBeLessThanOrEqual(640)
    expect(sheetRect.left - viewportRect.left).toBeCloseTo(viewportRect.right - sheetRect.right, 0)

    await page.viewport(844, 390)
    await expect.poll(() => sheet().element().getBoundingClientRect().top).toBeLessThanOrEqual(12)

    await page.viewport(1280, 800)
    await expect.element(sheet()).not.toBeInTheDocument()
  })
})
