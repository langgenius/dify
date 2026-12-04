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

const searchInput = () => page.getByRole('combobox', { name: 'Search documentation' })

describe('MobileNav bottom sheet', () => {
  beforeEach(async () => {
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
    document.documentElement.dataset.theme = 'light'
    document.documentElement.style.colorScheme = 'light'
  })

  it('shows only the wordmark and top-right navigation trigger in the mobile header', async () => {
    await page.viewport(390, 844)
    await renderMobileShell('/components/drawer')

    const header = document.querySelector<HTMLElement>('[data-site-header]')!
    const visibleButtons = Array.from(header.querySelectorAll('button')).filter(
      (button) => button.getBoundingClientRect().width > 0,
    )
    const visibleLinks = Array.from(header.querySelectorAll('a')).filter(
      (link) => link.getBoundingClientRect().width > 0,
    )

    expect(visibleLinks).toHaveLength(1)
    expect(visibleLinks[0]).toHaveAccessibleName('Dify UI home')
    expect(visibleButtons).toHaveLength(1)
    expect(visibleButtons[0]).toHaveAccessibleName('Open navigation')

    const logoRect = visibleLinks[0]!.getBoundingClientRect()
    const triggerRect = visibleButtons[0]!.getBoundingClientRect()
    expect(triggerRect.left).toBeGreaterThan(logoRect.right)
    expect(document.documentElement.clientWidth - triggerRect.right).toBeLessThanOrEqual(24)
  })

  it('opens at the initial peek snap point, keeps close button screen-reader-only until focused, and passes axe in light and dark themes', async () => {
    await page.viewport(390, 844)
    const { screen } = await renderMobileShell('/components/drawer')

    const trigger = screen.getByRole('button', { name: 'Open navigation' })
    const triggerElement = trigger.element()
    await userEvent.click(trigger)

    const dialog = page.getByRole('dialog', { name: 'Dify UI navigation' })
    await expect.element(dialog).toBeVisible()
    expect(triggerElement).toHaveAttribute('data-popup-open')
    expect(triggerElement).toHaveAttribute('aria-expanded', 'true')
    expect(dialog.element()).toHaveAttribute('data-swipe-direction', 'down')

    await expect
      .poll(() => {
        const rect = dialog.element().getBoundingClientRect()
        return Math.round(window.innerHeight - rect.top)
      })
      .toBeGreaterThanOrEqual(450)
    await expect
      .poll(() => {
        const rect = dialog.element().getBoundingClientRect()
        return Math.round(window.innerHeight - rect.top)
      })
      .toBeLessThanOrEqual(510)

    const closeButton = page.getByRole('button', { name: 'Close navigation' })
    expect(closeButton.element().getBoundingClientRect().width).toBeLessThanOrEqual(1)

    await userEvent.tab()
    await expect.element(closeButton).toHaveFocus()
    expect(closeButton.element().getBoundingClientRect().width).toBeGreaterThan(40)

    const nav = page.getByRole('navigation', { name: 'Documentation' })
    await expect.element(nav).toBeVisible()

    const activeLink = document.querySelector<HTMLAnchorElement>(
      '[data-mobile-nav] a[aria-current="page"]',
    )!
    expect(activeLink.getAttribute('href')).toBe('/components/drawer')
    await expect
      .poll(() => {
        const vp = activeLink.closest<HTMLElement>('.docs-scroll-fade')!
        const vpRect = vp.getBoundingClientRect()
        const linkRect = activeLink.getBoundingClientRect()
        return linkRect.top >= vpRect.top && linkRect.bottom <= vpRect.bottom
      })
      .toBe(true)

    for (const theme of ['light', 'dark'] as const) {
      document.documentElement.dataset.theme = theme
      document.documentElement.style.colorScheme = theme
      const results = await axe.run(dialog.element())
      expect(results.violations.map((violation) => violation.id)).toEqual([])
    }

    await userEvent.keyboard('{Escape}')
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('switches the drawer list to search results on input, restores navigation on clear, and navigates on selection', async () => {
    await page.viewport(390, 844)
    const { screen, router } = await renderMobileShell('/components/drawer')

    const trigger = screen.getByRole('button', { name: 'Open navigation' })
    await userEvent.click(trigger)

    const dialog = page.getByRole('dialog', { name: 'Dify UI navigation' })
    await expect.element(dialog).toBeVisible()
    await expect.element(page.getByRole('navigation', { name: 'Documentation' })).toBeVisible()

    await userEvent.click(searchInput())
    await expect.element(searchInput()).toHaveFocus()
    // Focusing search expands the sheet from peek to near full height.
    await expect
      .poll(() => Math.round(dialog.element().getBoundingClientRect().top))
      .toBeLessThanOrEqual(72)

    await userEvent.keyboard('dialog')
    await expect
      .element(page.getByRole('navigation', { name: 'Documentation' }))
      .not.toBeInTheDocument()
    const dialogOption = page.getByRole('option', { name: /^Dialog/ })
    await expect.element(dialogOption).toBeVisible()
    await expect.element(dialogOption).toHaveAttribute('data-highlighted')
    await expect.element(page.getByText('1 result', { exact: true })).toBeInTheDocument()

    const resultsAxe = await axe.run(dialog.element())
    expect(resultsAxe.violations.map((violation) => violation.id)).toEqual([])

    await userEvent.click(page.getByRole('button', { name: 'Clear search' }))
    await expect.element(searchInput()).toHaveValue('')
    await expect.element(page.getByRole('navigation', { name: 'Documentation' })).toBeVisible()

    await userEvent.keyboard('zzqxv')
    await expect.element(page.getByText('No results for “zzqxv”').first()).toBeVisible()
    await expect.element(page.getByRole('option')).not.toBeInTheDocument()
    await userEvent.keyboard('{Enter}{ArrowDown}{Enter}')
    await expect.element(searchInput()).toHaveFocus()
    expect(router.state.location.pathname).toBe('/components/drawer')
    const emptyAxe = await axe.run(dialog.element())
    expect(emptyAxe.violations.map((violation) => violation.id)).toEqual([])
    await userEvent.click(page.getByRole('button', { name: 'Clear search' }).last())
    await expect.element(page.getByRole('navigation', { name: 'Documentation' })).toBeVisible()

    await userEvent.keyboard('scrolling')
    const heading = page.getByRole('option', { name: /Scrolling body/ })
    await expect.element(heading).toBeVisible()
    await userEvent.keyboard('{ArrowDown}')
    await expect.element(heading).toHaveAttribute('data-highlighted')
    await expect
      .element(searchInput())
      .toHaveAttribute('aria-activedescendant', heading.element().id)
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await userEvent.keyboard('{ControlOrMeta>}{Enter}{/ControlOrMeta}')
    expect(open).toHaveBeenCalledWith('/components/dialog#scrolling-body', '_blank', 'noopener')
    expect(router.state.location.pathname).toBe('/components/drawer')

    await userEvent.clear(searchInput())
    await userEvent.keyboard('dialog')
    await expect.element(dialogOption).toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{Enter}')
    await expect.element(dialog).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/components/dialog')
    await expect.element(page.getByRole('heading', { level: 1, name: 'dialog' })).toHaveFocus()
  })

  it('moves focus to #main h1 on cross-page nav click and restores trigger focus on same-page or close button', async () => {
    await page.viewport(390, 844)
    const { screen, router } = await renderMobileShell('/components/drawer')

    const trigger = screen.getByRole('button', { name: 'Open navigation' })
    await userEvent.click(trigger)

    const dialog = page.getByRole('dialog', { name: 'Dify UI navigation' })
    await expect.element(dialog).toBeVisible()
    await expect.element(page.getByRole('navigation', { name: 'Documentation' })).toBeVisible()

    const activeLink = document.querySelector<HTMLAnchorElement>(
      '[data-mobile-nav] a[aria-current="page"]',
    )!
    await userEvent.click(activeLink)
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()

    await userEvent.click(trigger)
    await expect.element(dialog).toBeVisible()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()

    await userEvent.click(trigger)
    await expect.element(page.getByRole('navigation', { name: 'Documentation' })).toBeVisible()
    const dialogLink = document.querySelector<HTMLAnchorElement>(
      '[data-mobile-nav] a[href="/components/dialog"]',
    )!
    await userEvent.click(dialogLink)
    await expect.element(dialog).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/components/dialog')
    await expect.element(page.getByRole('heading', { level: 1, name: 'dialog' })).toHaveFocus()
  })

  it('toggles the site theme from the drawer footer and exposes the GitHub link', async () => {
    await page.viewport(390, 844)
    const { screen } = await renderMobileShell('/components/drawer')

    await userEvent.click(screen.getByRole('button', { name: 'Open navigation' }))
    const dialog = page.getByRole('dialog', { name: 'Dify UI navigation' })
    await expect.element(dialog).toBeVisible()

    await expect.element(dialog.getByRole('link', { name: 'GitHub repository' })).toBeVisible()
    expect(document.documentElement.dataset.theme).toBe('light')

    await userEvent.click(dialog.getByRole('button', { name: 'Switch to Dark theme' }))
    expect(document.documentElement.dataset.theme).toBe('dark')

    await userEvent.click(dialog.getByRole('button', { name: 'Switch to Light theme' }))
    expect(document.documentElement.dataset.theme).toBe('light')
  })

  it('centers the bottom sheet on tablet viewports, collapses to full height in landscape, and closes on desktop', async () => {
    await page.viewport(768, 1024)
    const { screen } = await renderMobileShell('/components/tooltip')

    const trigger = screen.getByRole('button', { name: 'Open navigation' })
    await userEvent.click(trigger)

    const dialog = page.getByRole('dialog', { name: 'Dify UI navigation' })
    await expect.element(dialog).toBeVisible()

    const tabletRect = dialog.element().getBoundingClientRect()
    expect(tabletRect.left).toBeGreaterThan(0)
    expect(tabletRect.width).toBeLessThanOrEqual(640)

    await page.viewport(844, 390)
    await expect
      .poll(() => Math.round(dialog.element().getBoundingClientRect().top))
      .toBeLessThanOrEqual(12)

    await page.viewport(1280, 800)
    await expect.element(dialog).not.toBeInTheDocument()
  })
})
