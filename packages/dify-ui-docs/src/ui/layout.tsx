import type { TOCItemType } from 'fumadocs-core/toc'
import type { TocEntry } from './toc'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createDrawerHandle,
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton, iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { Link, useRouter, useRouterState } from '@tanstack/react-router'
import * as React from 'react'
import { entryLocation, githubTree } from '../site/links'
import { defaultEntry, findNavigationEntry, navigation } from '../site/navigation'
import { pagePath } from '../site/paths'
import { CopyToastProvider } from './copy-button'
import { focusRingClassName } from './focus'
import { PageActions, PageNav } from './page-chrome'
import { SearchDialog, SearchTrigger } from './search'
import { SideNav, SideNavItem, SideNavLabel, SideNavList, SideNavSection } from './side-nav'
import { ThemeToggle } from './theme-toggle'
import { Toc } from './toc'

const mobileNavHandle = createDrawerHandle()

function DifyLogo({ className }: { className?: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 48 22" className={className}>
      <path
        className="fill-dify-logo-blue"
        d="M21.2 3.735c1.363 0 1.867-.836 1.867-1.867S22.562.002 21.2.002c-1.362 0-1.866.835-1.866 1.866 0 1.031.504 1.867 1.866 1.867ZM27.734 4.134v1.2h-3.067v2.668h3.067v6.667h-5.067V5.336H16v2.667h3.734v6.667h-4.4v2.667h20v-2.667h-4.667V8.003h4.667V5.336h-4.667V2.669h4.667V.002h-3.467a4.133 4.133 0 0 0-4.133 4.133Z"
      />
      <path
        className="fill-dify-logo-black"
        d="M5.667.001H0v17.333h5.667c7 0 9-4 9-8.667S12.667 0 5.667 0Zm.067 14.667H3.2v-12h2.534c4.024 0 5.733 1.976 5.733 6s-1.709 6-5.733 6ZM44.834 5.335l-2.667 8.667-2.667-8.667h-3.167l3.868 11.212c.403 1.167-.278 2.121-1.512 2.121h-1.356v2.667h1.993a4.133 4.133 0 0 0 3.889-2.734L48 5.335h-3.166Z"
      />
    </svg>
  )
}

function DifyWordmark() {
  return (
    <span
      aria-hidden="true"
      className="inline-flex -translate-y-0.5 items-baseline gap-1.75 whitespace-nowrap"
    >
      <DifyLogo className="h-5.25 w-auto shrink-0 translate-y-[4.45px]" />
      <svg
        aria-hidden="true"
        viewBox="0 0 10 18"
        className="h-[16.5px] w-[9px] shrink-0 text-text-quaternary"
      >
        <line
          x1="7.8"
          y1="1.2"
          x2="2.2"
          y2="16.8"
          stroke="currentColor"
          strokeWidth="1.25"
          strokeLinecap="round"
        />
      </svg>
      <span className="font-mono text-[1.09375rem] leading-none font-medium tracking-[0.02em] text-text-logo-text [font-variation-settings:'wght'_520]">
        UI
      </span>
    </span>
  )
}

const defaultPath = pagePath(defaultEntry)

function SiteLogo() {
  const isHome = useRouterState({ select: (state) => state.location.pathname === defaultPath })
  return (
    <Link
      {...entryLocation(defaultEntry)}
      aria-current={isHome ? 'page' : undefined}
      aria-label="Dify UI home"
      onClick={(event) => {
        if (!isHome || event.defaultPrevented || event.metaKey || event.ctrlKey) return
        event.preventDefault()
        const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches
        window.scrollTo({ top: 0, behavior: reduceMotion ? 'instant' : 'smooth' })
      }}
      className={cn(
        '-mx-1.5 inline-flex min-h-8 items-center rounded-lg px-1.5 hover:bg-state-base-hover active:bg-state-base-active',
        focusRingClassName,
      )}
    >
      <DifyWordmark />
    </Link>
  )
}

function DocsNavigation({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  return navigation
    .filter((section) => section.pages.length > 0)
    .map((section) => (
      <SideNavSection key={section.id}>
        <SideNavLabel>{section.title}</SideNavLabel>
        <SideNavList>
          {section.pages.map((page) => {
            const path = pagePath({ section: section.id, slug: page.slug })
            return (
              <SideNavItem
                key={page.slug}
                section={section.id}
                slug={page.slug}
                current={pathname === path}
                onClick={onNavigate}
              >
                {page.title}
              </SideNavItem>
            )
          })}
        </SideNavList>
      </SideNavSection>
    ))
}

function MobileNav() {
  const closedByNavigation = React.useRef(false)
  const wide = useMediaQuery('(min-width: 64rem)', {})

  React.useEffect(() => {
    if (wide) mobileNavHandle.close()
  }, [wide])

  return (
    <Drawer
      swipeDirection="left"
      handle={mobileNavHandle}
      onOpenChange={(open) => {
        if (open) closedByNavigation.current = false
      }}
    >
      <Tooltip>
        <TooltipTrigger
          render={
            <DrawerTrigger
              handle={mobileNavHandle}
              render={
                <IconButton size="lg" aria-label="Open navigation">
                  <span aria-hidden="true" className="i-ri-menu-line size-5" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>Navigation</TooltipContent>
      </Tooltip>
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup
            className="w-80"
            initialFocus={() =>
              document.querySelector<HTMLElement>('[data-mobile-nav] a[aria-current="page"]') ??
              true
            }
            finalFocus={() => !closedByNavigation.current}
          >
            <div className="flex h-14 shrink-0 items-center justify-between ps-5 pe-3">
              <DrawerTitle className="flex items-center">
                <DifyWordmark />
                <span className="sr-only">Dify UI</span>
              </DrawerTitle>
              <DrawerClose
                render={
                  <IconButton size="lg" aria-label="Close navigation">
                    <span aria-hidden="true" className="i-ri-close-line size-5" />
                  </IconButton>
                }
              />
            </div>
            <DrawerContent data-mobile-nav="" className="overflow-hidden">
              <SideNav aria-label="Documentation" className="h-full">
                <DocsNavigation
                  onNavigate={() => {
                    closedByNavigation.current = true
                    mobileNavHandle.close()
                  }}
                />
              </SideNav>
            </DrawerContent>
            <div className="shrink-0 border-t border-divider-subtle p-3">
              <a
                href={githubTree}
                className={cn(
                  'docs-small flex min-h-9 items-center gap-2 rounded-lg px-3 py-1.5 text-text-secondary hover:bg-state-base-hover hover:text-text-primary active:bg-state-base-active',
                  focusRingClassName,
                )}
              >
                <span aria-hidden="true" className="i-ri-github-fill size-4 shrink-0" />
                GitHub repository
                <span
                  aria-hidden="true"
                  className="ms-auto i-ri-arrow-right-up-line size-4 shrink-0 text-text-tertiary rtl:-scale-x-100"
                />
              </a>
            </div>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}

function SiteHeader() {
  return (
    <header
      data-site-header=""
      className="fixed inset-x-0 top-0 z-1 h-(--docs-header-height) border-b border-divider-subtle bg-background-default/90 backdrop-blur-sm"
    >
      <div className="mx-auto flex h-full w-full max-w-(--docs-shell-max-width) items-center gap-2 px-4 lg:px-6">
        <div className="lg:hidden">
          <MobileNav />
        </div>
        <div className="lg:w-[calc(var(--docs-sidebar-width)-1.5rem)]">
          <SiteLogo />
        </div>
        <div className="flex-1" />
        <div className="lg:hidden">
          <SearchTrigger variant="icon" />
        </div>
        <div className="max-lg:hidden">
          <SearchTrigger variant="field" />
        </div>
        <Tooltip>
          <TooltipTrigger
            render={
              <a
                href={githubTree}
                aria-label="GitHub repository"
                className={cn(iconButtonVariants({ size: 'lg' }), 'max-lg:hidden')}
              />
            }
          >
            <span aria-hidden="true" className="i-ri-github-fill size-5" />
          </TooltipTrigger>
          <TooltipContent>GitHub repository</TooltipContent>
        </Tooltip>
        <ThemeToggle />
      </div>
    </header>
  )
}

function useRouteFocus() {
  const router = useRouter()
  React.useEffect(
    () =>
      router.subscribe('onResolved', ({ fromLocation, toLocation, pathChanged }) => {
        if (!fromLocation || !pathChanged || fromLocation.pathname === toLocation.pathname) return
        requestAnimationFrame(() => {
          document.querySelector<HTMLElement>('#main h1')?.focus({ preventScroll: true })
        })
      }),
    [router],
  )
}

function DocsShell({ children }: { children: React.ReactNode }) {
  useRouteFocus()
  return (
    <TooltipProvider>
      <CopyToastProvider>
        <a
          href="#main"
          className={cn(
            'docs-small sr-only rounded-lg bg-components-button-primary-bg px-3 py-1.5 font-medium text-components-button-primary-text focus:not-sr-only focus:fixed focus:start-4 focus:top-3 focus:z-2 active:not-sr-only active:fixed active:start-4 active:top-3 active:z-2',
            focusRingClassName,
          )}
        >
          Skip to content
        </a>
        <SiteHeader />
        <div className="mx-auto w-full max-w-(--docs-shell-max-width) pt-(--docs-header-height) lg:grid lg:grid-cols-[var(--docs-sidebar-width)_minmax(0,1fr)]">
          <SideNav
            aria-label="Documentation"
            className="fixed start-[max(0px,calc(50%_-_var(--docs-shell-max-width)/2))] top-(--docs-header-height) bottom-0 w-(--docs-sidebar-width) border-e border-divider-subtle max-lg:hidden"
          >
            <DocsNavigation />
          </SideNav>
          <div className="min-w-0 lg:col-start-2">{children}</div>
        </div>
        <SearchDialog />
      </CopyToastProvider>
    </TooltipProvider>
  )
}

type DocsMainProps = {
  toc?: TocEntry[]
  children: React.ReactNode
}

function DocsMain({ toc = [], children }: DocsMainProps) {
  return (
    <div className="px-4 sm:px-8 lg:px-10 xl:grid xl:grid-cols-[minmax(0,1fr)_var(--docs-toc-width)] xl:gap-10 xl:ps-10 xl:pe-6">
      <main
        id="main"
        tabIndex={-1}
        className="mx-auto w-full max-w-(--docs-content-max-width) min-w-0 outline-hidden"
      >
        {children}
      </main>
      {toc.length >= 2 && (
        <div className="max-xl:hidden">
          <Toc
            entries={toc}
            className="fixed end-[max(1.5rem,calc(50%_-_var(--docs-shell-max-width)/2_+_1.5rem))] top-(--docs-header-height) bottom-0 w-(--docs-toc-width) pt-12 pb-6"
          />
        </div>
      )}
    </div>
  )
}

function tocEntries(items: readonly TOCItemType[]): TocEntry[] {
  return items.flatMap((item) =>
    (item.depth === 2 || item.depth === 3) && item.url.startsWith('#')
      ? [{ id: decodeURIComponent(item.url.slice(1)), title: item.title, depth: item.depth }]
      : [],
  )
}

function useCurrentEntry() {
  return useRouterState({
    select: (state) => {
      const [, section = '', slug = ''] = state.location.pathname.split('/')
      return findNavigationEntry(section, slug)
    },
  })
}

type DocsArticleProps = {
  title: string
  description?: string
  toc?: readonly TOCItemType[]
  children: React.ReactNode
}

function DocsArticle({ title, description, toc = [], children }: DocsArticleProps) {
  const entry = useCurrentEntry()
  return (
    <DocsMain toc={tocEntries(toc)}>
      <article className="docs-prose pt-8 pb-24 lg:pt-12">
        <header className="mb-7">
          <h1 tabIndex={-1} className="docs-title text-text-primary outline-hidden">
            {title}
          </h1>
          {description && <p className="docs-lead mt-3 text-text-tertiary">{description}</p>}
          {entry && <PageActions entry={entry} />}
        </header>
        {children}
        {entry && <PageNav entry={entry} />}
      </article>
    </DocsMain>
  )
}

export { DocsArticle, DocsMain, DocsShell }
