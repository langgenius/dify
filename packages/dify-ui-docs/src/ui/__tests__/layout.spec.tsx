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
import { findNavigationEntry } from '../../site/navigation'
import { CopyToastProvider } from '../copy-button'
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

describe('DocsShell layout and scrollbar gutters', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('aligns the TOC right edge with the header controls and centers the shell on wide viewports', async () => {
    await page.viewport(1920, 720)
    await renderDocsLayout()

    const header = document.querySelector<HTMLElement>('[data-site-header]')!
    const themeToggle = Array.from(header.querySelectorAll('button'))
      .filter((button) => button.getBoundingClientRect().width > 0)
      .at(-1)!
    const logoSvg = header.querySelector<SVGElement>('a[aria-label="Dify UI home"] svg')!
    const sideNav = Array.from(
      document.querySelectorAll<HTMLElement>('nav[aria-label="Documentation"]'),
    ).find((element) => element.getBoundingClientRect().width > 0)!
    const sideActive = sideNav.querySelector<HTMLElement>('a[aria-current="page"]')!
    const tocNav = page.getByRole('navigation', { name: 'On this page' }).element()

    const themeRect = themeToggle.getBoundingClientRect()
    const tocRect = tocNav.getBoundingClientRect()
    const sideRect = sideNav.getBoundingClientRect()

    expect(Math.abs(tocRect.right - themeRect.right)).toBeLessThanOrEqual(1)
    expect(sideRect.left).toBeGreaterThan(0)

    const sideTextRange = document.createRange()
    sideTextRange.selectNodeContents(sideActive)
    expect(
      Math.abs(sideTextRange.getBoundingClientRect().left - logoSvg.getBoundingClientRect().left),
    ).toBeLessThanOrEqual(1)
  })

  it('keeps SideNav item pills and long TOC labels clear of their vertical scrollbars', async () => {
    await page.viewport(1440, 640)
    await renderDocsLayout()

    const sideNav = Array.from(
      document.querySelectorAll<HTMLElement>('nav[aria-label="Documentation"]'),
    ).find((element) => element.getBoundingClientRect().width > 0)!
    const tocNav = page.getByRole('navigation', { name: 'On this page' }).element()

    let sideScrollbar: HTMLElement | null = null
    let tocScrollbar: HTMLElement | null = null
    await expect
      .poll(() => {
        sideScrollbar = sideNav.querySelector<HTMLElement>('[data-orientation="vertical"]')
        tocScrollbar = tocNav.querySelector<HTMLElement>('[data-orientation="vertical"]')
        return sideScrollbar !== null && tocScrollbar !== null
      })
      .toBe(true)

    const sideActive = sideNav.querySelector<HTMLElement>('a[aria-current="page"]')!
    const sideThumb = sideScrollbar!.firstElementChild!
    expect(sideScrollbar!.getBoundingClientRect().left).toBeGreaterThan(
      sideActive.getBoundingClientRect().right,
    )
    expect(sideThumb.getBoundingClientRect().left).toBeGreaterThanOrEqual(
      sideActive.getBoundingClientRect().right + 12,
    )

    const tocViewport = tocNav.querySelector<HTMLElement>('[data-dify-scroll-area-viewport]')!
    expect(tocViewport.scrollHeight).toBeGreaterThan(tocViewport.clientHeight)
    expect(tocViewport.scrollWidth).toBeLessThanOrEqual(tocViewport.clientWidth + 1)

    const tocThumb = tocScrollbar!.firstElementChild!
    for (const label of ['MenuCheckboxItemIndicator', 'ContextMenuCheckboxItemIndicator']) {
      const link = tocNav.querySelector<HTMLAnchorElement>(
        `a[href*="${label.toLowerCase().replaceAll(/[A-Z]/g, '')}"]`,
      )
      const target =
        link ??
        Array.from(tocNav.querySelectorAll<HTMLAnchorElement>('a')).find(
          (anchor) => anchor.textContent?.trim() === label,
        )!
      const textRange = document.createRange()
      textRange.selectNodeContents(target)
      expect(tocScrollbar!.getBoundingClientRect().left).toBeGreaterThan(
        target.getBoundingClientRect().right,
      )
      expect(tocThumb.getBoundingClientRect().left).toBeGreaterThanOrEqual(
        textRange.getBoundingClientRect().right + 12,
      )
    }
  })
})

describe('PageActions', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('keeps the Copy page button clickable while copying and prefetches on hover', async () => {
    const entry = findNavigationEntry('components', 'menu')!
    let resolveMarkdown: ((text: string) => void) | undefined
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveMarkdown = (text: string) => resolve(new Response(text))
        }),
    )
    vi.spyOn(navigator.clipboard, 'write').mockImplementation(async (items) => {
      for (const item of items) {
        await item.getType('text/plain')
      }
    })

    const screen = await render(
      <CopyToastProvider>
        <PageActions entry={entry} />
      </CopyToastProvider>,
    )

    const copyButton = screen.getByRole('button', { name: 'Copy page' })
    await userEvent.hover(copyButton)
    expect(fetchSpy).toHaveBeenCalledTimes(1)

    await userEvent.click(copyButton)
    await expect.element(copyButton).not.toBeDisabled()
    expect(copyButton.element()).not.toHaveAttribute('data-disabled')

    resolveMarkdown?.('# Menu')
    await expect.element(screen.getByRole('button', { name: 'Copied' })).toBeVisible()
    await expect.element(screen.getByRole('button', { name: 'Copied' })).not.toBeDisabled()
  })
})
