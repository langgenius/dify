import type { DrawerSnapPoint } from '@langgenius/dify-ui/drawer'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createDrawerHandle,
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
  DrawerVirtualKeyboardProvider,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useRouter } from '@tanstack/react-router'
import * as React from 'react'
import { focusRingClassName } from './focus'
import { focusHashTarget } from './search'

const mobileNavHandle = createDrawerHandle()

const loadMobileNavPanel = () => import('./search/mobile-panel')
const LazyMobileNavPanel = React.lazy(() =>
  loadMobileNavPanel().then((module) => ({ default: module.MobileNavPanel })),
)

function preloadMobileNavPanel() {
  void loadMobileNavPanel().catch(() => {})
}

// Open at a one-handed 30rem (~480px) peek detent (~57% on 390×844, ~47% on 768×1024),
// expanding to near full sheet (`1`) when dragged upward or when focusing the search input.
// On short landscape viewports (< 27rem), Base UI clamps and deduplicates both stops
// into a single full-height sheet automatically.
const initialSnapPoint: DrawerSnapPoint = '30rem'
const mobileNavSnapPoints: DrawerSnapPoint[] = [initialSnapPoint, 1]

function isModifiedClick(event: React.MouseEvent<HTMLAnchorElement>) {
  return event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0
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
  const [mounted, setMounted] = React.useState(false)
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
          setMounted(true)
          preloadMobileNavPanel()
        }
      }}
    >
      <Tooltip>
        <TooltipTrigger
          render={
            <DrawerTrigger
              handle={mobileNavHandle}
              onPointerDown={preloadMobileNavPanel}
              onPointerEnter={preloadMobileNavPanel}
              onFocus={preloadMobileNavPanel}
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
                {mounted && (
                  <React.Suspense
                    fallback={
                      <div className="flex shrink-0 flex-col border-b border-divider-subtle px-4 pt-2.5 pb-3">
                        <div
                          aria-hidden="true"
                          className="mx-auto mb-2.5 h-1 w-10 shrink-0 rounded-full bg-state-base-handle"
                        />
                        <div className="flex h-11 items-center gap-2.5 rounded-xl bg-components-input-bg-normal px-3.5 system-sm-regular text-text-tertiary">
                          <span
                            aria-hidden="true"
                            className="i-ri-loader-4-line size-4.5 shrink-0 motion-safe:animate-spin"
                          />
                          Loading navigation…
                        </div>
                      </div>
                    }
                  >
                    <LazyMobileNavPanel
                      renderNavigation={renderNavigation}
                      onNavLinkClick={handleNavLinkClick}
                      onSearchNavigate={handleSearchNavigate}
                      onExpand={handleExpand}
                      onClose={() => mobileNavHandle.close()}
                    />
                  </React.Suspense>
                )}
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
