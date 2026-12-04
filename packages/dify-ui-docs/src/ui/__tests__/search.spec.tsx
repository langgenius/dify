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
      structuredData: {
        headings: [],
        contents: [],
      },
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

async function renderShell() {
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
    history: createMemoryHistory({ initialEntries: ['/components/button'] }),
  })
  await router.load()
  const screen = await render(<RouterProvider router={router} />)
  return { screen, router }
}

const input = () => page.getByRole('combobox', { name: 'Search documentation' })

describe('SearchDialog', () => {
  beforeEach(async () => {
    await page.viewport(1280, 800)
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
  })

  it('opens from the trigger, the modifier shortcut and the slash key', async () => {
    const { screen } = await renderShell()
    const trigger = screen.getByRole('button', { name: 'Search docs' })
    const triggerElement = trigger.element()

    await userEvent.click(trigger)
    await expect.element(input()).toHaveFocus()
    expect(triggerElement).toHaveAttribute('data-popup-open')
    await userEvent.keyboard('{Escape}')
    await expect.element(input()).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()

    await userEvent.keyboard('{ControlOrMeta>}k{/ControlOrMeta}')
    await expect.element(input()).toHaveFocus()
    await userEvent.keyboard('{ControlOrMeta>}k{/ControlOrMeta}')
    await expect.element(input()).not.toBeInTheDocument()

    await userEvent.keyboard('/')
    await expect.element(input()).toHaveFocus()
    await expect.element(input()).toHaveValue('')
  })

  it('suggests pages before typing and has no axe violations', async () => {
    const { screen } = await renderShell()
    await userEvent.click(screen.getByRole('button', { name: 'Search docs' }))

    await expect.element(page.getByRole('group', { name: 'Get started' })).toBeVisible()
    await expect
      .element(page.getByRole('option', { name: 'Overview' }))
      .toHaveAttribute('data-highlighted')

    const results = await axe.run(page.getByRole('dialog').element())
    expect(results.violations.map((violation) => violation.id)).toEqual([])
  })

  it('searches, moves the highlight with arrows and opens the result on Enter', async () => {
    const { router } = await renderShell()
    await userEvent.keyboard('{ControlOrMeta>}k{/ControlOrMeta}')
    await userEvent.keyboard('dialog')

    const dialogOption = page.getByRole('option', { name: /^Dialog/ })
    await expect.element(dialogOption).toHaveAttribute('data-highlighted')
    await expect.element(page.getByRole('group', { name: /Dialog/ })).toBeVisible()
    await expect.element(page.getByText('1 result', { exact: true })).toBeInTheDocument()

    await userEvent.clear(input())
    await userEvent.keyboard('scrolling')
    const heading = page.getByRole('option', { name: /Scrolling body/ })
    await expect.element(heading).toBeVisible()
    await userEvent.keyboard('{ArrowDown}')
    await expect.element(heading).toHaveAttribute('data-highlighted')
    await expect.element(input()).toHaveAttribute('aria-activedescendant', heading.element().id)

    await userEvent.clear(input())
    await userEvent.keyboard('dialog')
    await expect.element(dialogOption).toHaveAttribute('data-highlighted')
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await userEvent.keyboard('{ControlOrMeta>}{Enter}{/ControlOrMeta}')
    expect(open).toHaveBeenCalledWith('/components/dialog', '_blank', 'noopener')
    expect(router.state.location.pathname).toBe('/components/button')
    await userEvent.keyboard('{Enter}')
    await expect.element(input()).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/components/dialog')
    await expect.element(page.getByRole('heading', { level: 1, name: 'dialog' })).toHaveFocus()
  })

  it('does not navigate on Enter when nothing matches and closes with Escape', async () => {
    const { screen, router } = await renderShell()
    const trigger = screen.getByRole('button', { name: 'Search docs' })
    await userEvent.click(trigger)
    await userEvent.keyboard('zzqxv')

    await expect.element(page.getByText('No results for “zzqxv”').first()).toBeVisible()
    await expect.element(page.getByRole('option')).not.toBeInTheDocument()
    await userEvent.keyboard('{Enter}{ArrowDown}{Enter}')
    await expect.element(input()).toHaveFocus()
    expect(router.state.location.pathname).toBe('/components/button')
    const results = await axe.run(page.getByRole('dialog').element())
    expect(results.violations.map((violation) => violation.id)).toEqual([])

    await userEvent.keyboard('{Escape}')
    await expect.element(input()).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })
})
