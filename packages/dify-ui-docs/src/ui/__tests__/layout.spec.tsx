import type { TocEntry } from '../toc'
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from '@tanstack/react-router'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { npmPackage, packageVersion } from '../../site/links'
import { findNavigationEntry } from '../../site/navigation'
import { DocsMain, DocsShell } from '../layout'
import { PageActions } from '../page-chrome'

const overflowingToc: TocEntry[] = [
  { id: 'usage', title: 'Usage guidelines', depth: 2 },
  { id: 'api', title: 'API reference', depth: 2 },
  { id: 'menu-checkbox-item-indicator', title: 'MenuCheckboxItemIndicator', depth: 3 },
  {
    id: 'context-menu-checkbox-item-indicator',
    title: 'ContextMenuCheckboxItemIndicator',
    depth: 3,
  },
  ...Array.from({ length: 24 }, (_, index) => ({
    id: `section-${index + 1}`,
    title: `MenuSectionItem${index + 1}`,
    depth: 3 as const,
  })),
]

async function renderDocsLayout(toc: TocEntry[] = overflowingToc) {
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
    component: () => (
      <DocsMain toc={toc}>
        <article className="docs-prose pt-8 pb-24 lg:pt-12">
          <h1 tabIndex={-1}>Menu</h1>
          {toc.map((entry) => (
            <section key={entry.id} style={{ height: 120 }}>
              <h2 id={entry.id}>{entry.title}</h2>
            </section>
          ))}
        </article>
      </DocsMain>
    ),
  })
  const router = createRouter({
    routeTree: rootRoute.addChildren([pageRoute]),
    history: createMemoryHistory({ initialEntries: ['/components/menu'] }),
  })
  await router.load()
  return render(<RouterProvider router={router} />)
}

function visibleSideNav() {
  return page
    .getByRole('navigation', { name: 'Documentation' })
    .elements()
    .find((element) => element.getBoundingClientRect().width > 0)!
}

function textRect(element: Element) {
  const range = document.createRange()
  range.selectNodeContents(element)
  return range.getBoundingClientRect()
}

describe('DocsShell layout', () => {
  it('aligns the side navigation with the wordmark and the TOC with the header controls', async () => {
    await page.viewport(1920, 720)
    await renderDocsLayout()
    await document.fonts.ready

    const header = page.getByRole('banner')
    const themeToggle = header.getByRole('button', { name: 'Switch to dark theme' }).element()
    const logo = header.getByRole('link', { name: 'Dify UI home' }).element().querySelector('svg')!
    const sideActive = visibleSideNav().querySelector('a[aria-current="page"]')!
    const tocNav = page.getByRole('navigation', { name: 'On this page' }).element()

    expect(tocNav.getBoundingClientRect().right).toBeCloseTo(
      themeToggle.getBoundingClientRect().right,
      0,
    )
    expect(textRect(sideActive).left).toBeCloseTo(logo.getBoundingClientRect().left, 0)

    const npmLink = page.getByRole('link', { name: `npm ${packageVersion} package` })
    await expect.element(npmLink).toBeVisible()
    await expect.element(npmLink).toHaveAttribute('href', npmPackage)
    expect(npmLink.element().textContent).toContain(packageVersion)
  })

  it('keeps SideNav item pills and long TOC labels clear of their scrollbars', async () => {
    await page.viewport(1440, 640)
    await renderDocsLayout()
    await document.fonts.ready

    const sideNav = visibleSideNav()
    const tocNav = page.getByRole('navigation', { name: 'On this page' })

    let sideScrollbar: HTMLElement | null = null
    let tocScrollbar: HTMLElement | null = null
    await expect
      .poll(() => {
        sideScrollbar = sideNav.querySelector<HTMLElement>('[data-orientation="vertical"]')
        tocScrollbar = tocNav.element().querySelector<HTMLElement>('[data-orientation="vertical"]')
        return sideScrollbar !== null && tocScrollbar !== null
      })
      .toBe(true)

    const sideActive = sideNav.querySelector<HTMLElement>('a[aria-current="page"]')!
    expect(sideScrollbar!.getBoundingClientRect().left).toBeGreaterThan(
      sideActive.getBoundingClientRect().right,
    )
    expect(sideScrollbar!.firstElementChild!.getBoundingClientRect().left).toBeGreaterThanOrEqual(
      sideActive.getBoundingClientRect().right + 12,
    )

    const tocThumb = tocScrollbar!.firstElementChild!
    for (const label of ['MenuCheckboxItemIndicator', 'ContextMenuCheckboxItemIndicator']) {
      const link = tocNav.getByRole('link', { name: label }).element()
      expect(tocScrollbar!.getBoundingClientRect().left).toBeGreaterThan(
        link.getBoundingClientRect().right,
      )
      expect(tocThumb.getBoundingClientRect().left).toBeGreaterThanOrEqual(
        textRect(link).right + 12,
      )
    }
  })

  it('skips navigation into main without letting main capture pointer focus from inputs', async () => {
    await page.viewport(1440, 720)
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
      component: () => (
        <DocsMain>
          <article className="docs-prose pt-8 pb-24 lg:pt-12">
            <h1 tabIndex={-1}>Input</h1>
            <button type="button">Copy page</button>
            <div data-docs-demo="" className="flex min-h-40 items-center justify-center p-10">
              <input aria-label="App name" />
            </div>
          </article>
        </DocsMain>
      ),
    })
    const router = createRouter({
      routeTree: rootRoute.addChildren([pageRoute]),
      history: createMemoryHistory({ initialEntries: ['/components/input'] }),
    })
    await router.load()
    const screen = await render(<RouterProvider router={router} />)

    const main = screen.getByRole('main')
    const skipLink = screen.getByRole('link', { name: 'Skip to content' })
    const copyButton = screen.getByRole('button', { name: 'Copy page' })
    const input = screen.getByRole('textbox', { name: 'App name' })

    await expect.element(main).not.toHaveAttribute('tabindex')

    await userEvent.tab()
    await expect.element(skipLink).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await userEvent.tab()
    await expect.element(copyButton).toHaveFocus()

    await input.click()
    await expect.element(input).toHaveFocus()

    const demo = screen.container.querySelector<HTMLElement>('[data-docs-demo]')!
    await userEvent.click(demo, { position: { x: 12, y: 80 } })
    await expect.element(input).not.toHaveFocus()
    expect(document.activeElement).not.toBe(main.element())
  })
})

describe('PageActions', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('prefetches the Markdown on hover, stays clickable while copying and copies the page', async () => {
    const entry = findNavigationEntry('components', 'menu')!
    let resolveMarkdown!: (text: string) => void
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveMarkdown = (text: string) => resolve(new Response(text))
        }),
    )
    let copied: string | undefined
    vi.spyOn(navigator.clipboard, 'write').mockImplementation(async ([item]) => {
      copied = await (await item!.getType('text/plain')).text()
    })

    const screen = await render(<PageActions entry={entry} />)

    const copyButton = screen.getByRole('button', { name: 'Copy page' })
    await userEvent.hover(copyButton)
    await expect
      .poll(() =>
        fetchSpy.mock.calls.map(([request]) =>
          request instanceof Request ? request.url : request.toString(),
        ),
      )
      .toEqual(['/components/menu.md'])

    await userEvent.click(copyButton)
    await expect.element(copyButton).toBeEnabled()

    resolveMarkdown('# Menu')
    await expect.element(screen.getByRole('button', { name: 'Copied' })).toBeEnabled()
    await expect.element(screen.getByRole('status')).toHaveTextContent('Page copied as Markdown')
    expect(copied).toBe('# Menu')
    expect(fetchSpy).toHaveBeenCalledTimes(1)
  })

  it('places View as Markdown before Copy page and keeps its position stable when copied', async () => {
    await page.viewport(1280, 720)
    const entry = findNavigationEntry('components', 'button')!
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('# Button'))
    vi.spyOn(navigator.clipboard, 'write').mockResolvedValue()

    const screen = await render(<PageActions entry={entry} />)
    await document.fonts.ready

    const markdownLink = screen.getByRole('link', { name: 'View as Markdown' })
    const copyButton = screen.getByRole('button', { name: 'Copy page' })

    const markdownRectBefore = markdownLink.element().getBoundingClientRect()
    const copyRectBefore = copyButton.element().getBoundingClientRect()
    expect(
      markdownLink.element().compareDocumentPosition(copyButton.element()) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(markdownRectBefore.right).toBeLessThanOrEqual(copyRectBefore.left)

    await userEvent.click(copyButton)
    await expect.element(screen.getByRole('button', { name: 'Copied' })).toBeVisible()

    const markdownRectAfter = markdownLink.element().getBoundingClientRect()
    expect(markdownRectAfter.left).toBe(markdownRectBefore.left)
    expect(markdownRectAfter.right).toBe(markdownRectBefore.right)
  })
})
