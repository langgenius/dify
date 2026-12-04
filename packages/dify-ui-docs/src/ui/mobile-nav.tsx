import type { DrawerSnapPoint } from '@langgenius/dify-ui/drawer'
import type { SearchResult, SearchResultGroup } from '../search/types'
import { Autocomplete } from '@base-ui/react/autocomplete'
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
  DrawerVirtualKeyboardProvider,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useRouter, useRouterState } from '@tanstack/react-router'
import * as React from 'react'
import { githubTree } from '../site/links'
import { focusRingClassName, insetFocusRingClassName } from './focus'
import { textLinkClassName } from './link'
import { focusHashTarget, isComposing, prefetchSearchIndex, useDocsSearch } from './search'
import { SearchResultItem } from './search/result'
import { StateMessage } from './search/state-message'
import { revealCurrent } from './side-nav'
import { toggleTheme } from './theme-toggle'

const mobileNavHandle = createDrawerHandle()

// Open at a one-handed 30rem (~480px) peek detent (~57% on 390×844, ~47% on 768×1024),
// expanding to near full sheet (`1`) when dragged upward or when focusing the search input.
// On short landscape viewports (< 27rem), Base UI clamps and deduplicates both stops
// into a single full-height sheet automatically.
const initialSnapPoint: DrawerSnapPoint = '30rem'
const mobileNavSnapPoints: DrawerSnapPoint[] = [initialSnapPoint, 1]

function isModifiedClick(event: React.MouseEvent<HTMLAnchorElement>) {
  return event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0
}

type MobileNavPanelProps = {
  renderNavigation: (
    onNavigate: (event: React.MouseEvent<HTMLAnchorElement>) => void,
  ) => React.ReactNode
  onNavLinkClick: (event: React.MouseEvent<HTMLAnchorElement>) => void
  onSearchNavigate: (url: string) => void
  onExpand: () => void
  onClose: () => void
}

function MobileNavPanel({
  renderNavigation,
  onNavLinkClick,
  onSearchNavigate,
  onExpand,
  onClose,
}: MobileNavPanelProps) {
  const [query, setQuery] = React.useState('')
  const highlightedRef = React.useRef<SearchResult | undefined>(undefined)
  const scrollViewportRef = React.useRef<HTMLDivElement>(null)
  const inputRef = React.useRef<HTMLInputElement>(null)
  const pathname = useRouterState({ select: (state) => state.location.pathname })

  const { trimmed, hasQuery, results, noResults, isLoadingSlow, isError, status, retry } =
    useDocsSearch(query)
  const groups = hasQuery && results ? results : []

  React.useEffect(() => {
    const selector = `a[href="${CSS.escape(pathname)}"]`
    // Wait one frame for the snap-point offset padding to settle before measuring
    // viewport.clientHeight; on mount the sheet starts off-screen so there is no flash.
    const frame = requestAnimationFrame(() => {
      revealCurrent(scrollViewportRef.current, selector)
    })
    return () => cancelAnimationFrame(frame)
  }, [pathname])

  const handleQueryChange = (nextValue: string) => {
    setQuery(nextValue)
    if (nextValue.trim() === '') highlightedRef.current = undefined
    else onExpand()
    scrollViewportRef.current?.scrollTo({ top: 0, left: 0 })
  }

  return (
    <Autocomplete.Root
      items={groups}
      inline
      open={hasQuery}
      autoHighlight={hasQuery ? 'always' : false}
      keepHighlight={hasQuery}
      filter={null}
      value={query}
      onValueChange={handleQueryChange}
      itemToStringValue={(item: SearchResult) => item.title}
      onItemHighlighted={(item: SearchResult | undefined) => {
        highlightedRef.current = item
      }}
      onOpenChange={(open, details) => {
        if (!open && details.reason === 'escape-key') onClose()
      }}
    >
      <div
        data-mobile-nav-header=""
        className="shrink-0 cursor-grab touch-none border-b border-divider-subtle px-4 pt-2.5 pb-3 select-none active:cursor-grabbing [@media(max-height:27rem)]:pt-2 [@media(max-height:27rem)]:pb-2"
      >
        <div
          aria-hidden="true"
          className="mx-auto mb-2.5 h-1 w-10 shrink-0 rounded-full bg-state-base-handle [@media(max-height:27rem)]:mb-1.5"
        />
        <div
          className={cn(
            'flex h-11 min-w-0 items-center gap-2.5 rounded-xl bg-components-input-bg-normal ps-3.5 pe-1.5 transition-[background-color] duration-150 ease-out [@media(max-height:27rem)]:h-10',
            'has-[input:focus]:bg-components-input-bg-active has-[input:focus]:outline-2 has-[input:focus]:outline-offset-0 has-[input:focus]:outline-state-accent-solid',
          )}
        >
          <span
            aria-hidden="true"
            className="i-ri-search-line size-4.5 shrink-0 text-text-tertiary"
          />
          <Autocomplete.Input
            ref={inputRef}
            aria-label="Search documentation"
            aria-expanded={hasQuery}
            placeholder="Search docs"
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
            onFocus={onExpand}
            className="h-full min-w-0 flex-1 bg-transparent text-base text-components-input-text-filled caret-primary-600 outline-hidden select-text placeholder:text-components-input-text-placeholder"
            onKeyDown={(event) => {
              if (event.key === 'Escape' && isComposing(event)) {
                event.stopPropagation()
                return
              }
              const item = highlightedRef.current
              if (event.key !== 'Enter' || isComposing(event) || !hasQuery || !item) return
              event.preventDefault()
              event.preventBaseUIHandler()
              if (event.metaKey || event.ctrlKey) window.open(item.url, '_blank', 'noopener')
              else onSearchNavigate(item.url)
            }}
          />
          {query !== '' && (
            <Autocomplete.Clear
              aria-label="Clear search"
              className={cn(
                'relative flex size-8 shrink-0 touch-manipulation items-center justify-center rounded-lg text-text-quaternary transition-[transform,background-color,color] duration-100 ease-out [-webkit-tap-highlight-color:transparent] after:absolute after:-inset-1.5 active:scale-95 active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100',
                '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover [@media(hover:hover)_and_(pointer:fine)]:hover:text-text-tertiary',
                insetFocusRingClassName,
              )}
            >
              <span aria-hidden="true" className="i-ri-close-circle-fill size-4.5" />
            </Autocomplete.Clear>
          )}
        </div>
      </div>

      <DrawerContent data-mobile-nav="" className="touch-auto overflow-hidden">
        <ScrollArea className="h-full min-h-0 flex-1">
          <ScrollAreaViewport
            ref={scrollViewportRef}
            className="docs-scroll-fade relative touch-pan-y scroll-pt-2 scroll-pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+1.5rem)] overflow-x-hidden overflow-y-auto overscroll-y-contain"
          >
            <ScrollAreaContent
              style={{ minWidth: 0 }}
              className="pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+1rem)]"
            >
              <Autocomplete.Status className="sr-only">{status}</Autocomplete.Status>
              {hasQuery ? (
                <div className="pt-1">
                  {isLoadingSlow && (
                    <StateMessage
                      compact
                      icon="i-ri-loader-4-line motion-safe:animate-spin"
                      title="Loading search…"
                    />
                  )}
                  {isError && (
                    <StateMessage
                      compact
                      icon="i-ri-error-warning-line"
                      title="Search is unavailable"
                    >
                      <p className="system-xs-regular text-text-tertiary">
                        The search index didn&rsquo;t load.{' '}
                        <button
                          type="button"
                          onClick={retry}
                          className={cn(
                            textLinkClassName,
                            'inline-flex min-h-11 touch-manipulation items-center',
                          )}
                        >
                          Try again
                        </button>
                      </p>
                    </StateMessage>
                  )}
                  {noResults && (
                    <StateMessage
                      compact
                      icon="i-ri-search-eye-line"
                      title={`No results for “${trimmed}”`}
                    >
                      <p className="system-xs-regular text-text-tertiary">
                        Try a component name, a guide topic or a prop such as nativeButton.
                      </p>
                      <button
                        type="button"
                        onClick={() => {
                          handleQueryChange('')
                          inputRef.current?.focus({ preventScroll: true })
                        }}
                        className={cn(
                          textLinkClassName,
                          'mt-1 inline-flex min-h-11 touch-manipulation items-center system-xs-medium',
                        )}
                      >
                        Clear search
                      </button>
                    </StateMessage>
                  )}
                  <Autocomplete.List className="px-2 pb-2 outline-hidden empty:hidden">
                    {(group: SearchResultGroup) => (
                      <Autocomplete.Group
                        key={group.id}
                        items={group.items}
                        className="pt-2 first:pt-1"
                      >
                        <Autocomplete.GroupLabel className="flex min-w-0 items-baseline gap-1.5 px-3 pt-1 pb-1.5 system-xs-medium text-text-tertiary">
                          <span className="truncate">{group.label}</span>
                          {group.meta !== '' && (
                            <span className="shrink-0 text-text-quaternary">{group.meta}</span>
                          )}
                        </Autocomplete.GroupLabel>
                        <Autocomplete.Collection>
                          {(item: SearchResult) => (
                            <SearchResultItem
                              key={item.id}
                              item={item}
                              query={trimmed}
                              variant="mobile"
                              onNavigate={onSearchNavigate}
                            />
                          )}
                        </Autocomplete.Collection>
                      </Autocomplete.Group>
                    )}
                  </Autocomplete.List>
                </div>
              ) : (
                <nav
                  aria-label="Documentation"
                  className="px-3 pt-4 pb-2 [&_li>a]:min-h-10 [&_li>a]:touch-manipulation [&_li>a]:py-2 [&_li>a]:[-webkit-tap-highlight-color:transparent] pointer-coarse:[&_li>a]:min-h-11"
                >
                  {renderNavigation(onNavLinkClick)}
                </nav>
              )}
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar
            orientation="vertical"
            className="me-1 pt-2 pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+0.5rem)]"
          >
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>
      </DrawerContent>

      {!hasQuery && (
        <div
          data-mobile-nav-footer=""
          className="flex shrink-0 items-center justify-between gap-2 border-t border-divider-subtle bg-components-panel-bg px-3 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom,0px))] [@media(max-height:27rem)]:py-1.5"
        >
          <a
            href={githubTree}
            className={cn(
              'docs-small inline-flex min-h-10 touch-manipulation items-center gap-2 rounded-lg px-2.5 text-text-secondary transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent] hover:bg-state-base-hover hover:text-text-primary active:scale-[0.98] active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100 pointer-coarse:min-h-11',
              focusRingClassName,
            )}
          >
            <span aria-hidden="true" className="i-ri-github-fill size-4.5 shrink-0" />
            <span>
              GitHub<span className="sr-only"> repository</span>
            </span>
            <span
              aria-hidden="true"
              className="i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-tertiary rtl:-scale-x-100"
            />
          </a>
          <button
            type="button"
            onClick={toggleTheme}
            className={cn(
              'docs-small inline-flex min-h-10 cursor-pointer touch-manipulation items-center gap-2 rounded-lg px-2.5 text-text-secondary transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent] hover:bg-state-base-hover hover:text-text-primary active:scale-[0.98] active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100 pointer-coarse:min-h-11',
              focusRingClassName,
            )}
          >
            <span aria-hidden="true" className="i-ri-moon-line size-4.5 shrink-0 dark:hidden" />
            <span
              aria-hidden="true"
              className="i-ri-sun-line hidden size-4.5 shrink-0 dark:block"
            />
            <span className="dark:hidden">
              <span className="sr-only">Switch to </span>Dark theme
            </span>
            <span className="hidden dark:inline">
              <span className="sr-only">Switch to </span>Light theme
            </span>
          </button>
        </div>
      )}
    </Autocomplete.Root>
  )
}

type MobileNavProps = {
  renderNavigation: (
    onNavigate: (event: React.MouseEvent<HTMLAnchorElement>) => void,
  ) => React.ReactNode
}

function MobileNav({ renderNavigation }: MobileNavProps) {
  const router = useRouter()
  const popupRef = React.useRef<HTMLDivElement>(null)
  const isOpenRef = React.useRef(false)
  const skipFinalFocusRef = React.useRef(false)
  const [snapPoint, setSnapPoint] = React.useState<DrawerSnapPoint>(initialSnapPoint)
  const wide = useMediaQuery('(min-width: 64rem)', {})

  React.useEffect(() => {
    if (wide) mobileNavHandle.close()
  }, [wide])

  const handleNavLinkClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (event.defaultPrevented || isModifiedClick(event)) return
    const isCurrent = event.currentTarget.getAttribute('aria-current') === 'page'
    // Cross-page navigation lets useRouteFocus move focus to the new page's h1;
    // tapping the current page scrolls to top and returns focus to the trigger.
    skipFinalFocusRef.current = !isCurrent
    mobileNavHandle.close()
  }

  const handleSearchNavigate = (url: string) => {
    const [pathname, hash] = url.split('#')
    const samePage = pathname === router.state.location.pathname
    skipFinalFocusRef.current = !samePage || Boolean(hash)
    mobileNavHandle.close()
    void router.navigate({ href: url }).then(() => {
      if (samePage && hash) requestAnimationFrame(() => focusHashTarget(hash))
    })
  }

  const handleExpand = () => {
    // Defer to a microtask so focusing the search input inside DrawerVirtualKeyboardProvider's
    // touchend handler isn't overwritten by DrawerViewport's trailing swipe-release snap settle.
    queueMicrotask(() => {
      if (isOpenRef.current) setSnapPoint(1)
    })
  }

  return (
    <Drawer
      swipeDirection="down"
      snapPoints={mobileNavSnapPoints}
      snapPoint={snapPoint}
      onSnapPointChange={(next) => {
        if (isOpenRef.current && next !== null) setSnapPoint(next)
      }}
      handle={mobileNavHandle}
      onOpenChange={(open) => {
        isOpenRef.current = open
        if (open) {
          skipFinalFocusRef.current = false
          setSnapPoint(initialSnapPoint)
          prefetchSearchIndex()
        }
      }}
    >
      <Tooltip>
        <TooltipTrigger
          render={
            <DrawerTrigger
              handle={mobileNavHandle}
              onPointerDown={prefetchSearchIndex}
              onPointerEnter={prefetchSearchIndex}
              onFocus={prefetchSearchIndex}
              render={
                <IconButton
                  size="lg"
                  aria-label="Open navigation"
                  className={cn(
                    'relative touch-manipulation transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent]',
                    'active:scale-95 active:bg-state-base-active',
                    'data-popup-open:bg-state-base-active data-popup-open:text-text-primary',
                    "pointer-coarse:after:absolute pointer-coarse:after:-inset-1.5 pointer-coarse:after:content-['']",
                    'motion-reduce:transition-none motion-reduce:active:scale-100',
                  )}
                >
                  <span aria-hidden="true" className="i-ri-menu-line size-5" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>Navigation</TooltipContent>
      </Tooltip>
      <DrawerVirtualKeyboardProvider>
        <DrawerPortal>
          <DrawerBackdrop
            className={cn(
              'fixed inset-0 min-h-dvh overflow-hidden overscroll-contain',
              // Keep a soft 0.6x scrim at the initial peek stop, deepening to 1x when
              // expanded and fading cleanly to 0 on enter/exit (Base UI sets swipe-progress to 1
              // at the lower snap stop).
              'opacity-[calc(1-0.4*var(--drawer-swipe-progress,0))]',
              'duration-300 ease-[cubic-bezier(0.32,0.72,0,1)]',
              'data-ending-style:duration-[calc(var(--drawer-swipe-strength,1)*360ms)]',
              'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out',
            )}
          />
          <DrawerViewport className="flex items-end justify-center">
            <DrawerPopup
              ref={popupRef}
              initialFocus={popupRef}
              finalFocus={() => !skipFinalFocusRef.current}
              className={cn(
                'relative overflow-visible will-change-transform',
                'data-[swipe-direction=down]:inset-x-auto data-[swipe-direction=down]:bottom-auto',
                'data-[swipe-direction=down]:w-full sm:data-[swipe-direction=down]:mx-auto sm:data-[swipe-direction=down]:w-[calc(100%-4rem)] sm:data-[swipe-direction=down]:max-w-160',
                'data-[swipe-direction=down]:h-[calc(100dvh-0.5rem)] data-[swipe-direction=down]:max-h-none [@media(min-height:27rem)]:data-[swipe-direction=down]:h-[calc(100dvh-var(--docs-header-height))]',
                // Keep the sheet content aligned to the viewport bottom across peek <-> full
                // transitions without squishing header and footer while swiping down past peek.
                '[padding-bottom:clamp(0px,calc(var(--drawer-snap-point-offset,0px)+var(--drawer-swipe-movement-y,0px)),var(--drawer-snap-point-offset,0px))]',
                'transition-[transform,padding-bottom,opacity,box-shadow] duration-[340ms] ease-[cubic-bezier(0.32,0.72,0,1)]',
                'data-ending-style:duration-[calc(var(--drawer-swipe-strength,1)*360ms)] data-swiping:duration-0',
                'data-ending-style:shadow-none data-starting-style:shadow-none',
                'data-starting-style:data-[swipe-direction=down]:transform-[translateY(calc(100%+2px))]',
                'data-ending-style:data-[swipe-direction=down]:transform-[translateY(calc(100%+4rem))]',
                "after:pointer-events-none after:absolute after:inset-x-0 after:top-full after:h-16 after:bg-components-panel-bg after:content-['']",
                'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out',
                'motion-reduce:data-ending-style:opacity-0 motion-reduce:data-starting-style:opacity-0',
                'motion-reduce:data-starting-style:data-[swipe-direction=down]:transform-[translateY(var(--drawer-snap-point-offset,0px))]',
                'motion-reduce:data-ending-style:data-[swipe-direction=down]:transform-[translateY(var(--drawer-snap-point-offset,0px))]',
              )}
            >
              <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden rounded-t-[inherit]">
                <DrawerTitle className="sr-only">Dify UI navigation</DrawerTitle>
                <DrawerClose
                  className={cn(
                    'sr-only rounded-lg bg-components-button-primary-bg system-sm-medium text-components-button-primary-text shadow-xs',
                    'focus:not-sr-only focus:absolute focus:end-5 focus:top-8 focus:z-10 focus:px-3 focus:py-1.5 [@media(max-height:27rem)]:focus:top-6',
                    focusRingClassName,
                  )}
                >
                  Close navigation
                </DrawerClose>
                <MobileNavPanel
                  renderNavigation={renderNavigation}
                  onNavLinkClick={handleNavLinkClick}
                  onSearchNavigate={handleSearchNavigate}
                  onExpand={handleExpand}
                  onClose={() => mobileNavHandle.close()}
                />
              </div>
            </DrawerPopup>
          </DrawerViewport>
        </DrawerPortal>
      </DrawerVirtualKeyboardProvider>
    </Drawer>
  )
}

export { MobileNav, mobileNavHandle }
export type { MobileNavProps }
