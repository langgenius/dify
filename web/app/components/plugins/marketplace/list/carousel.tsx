'use client'

import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import emblaAutoplay from 'embla-carousel-autoplay'
import useEmblaCarousel from 'embla-carousel-react'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from '#i18n'
import { MARKETPLACE_CONTAINER_ID } from '../constants'
import styles from './carousel.module.css'
import { CAROUSEL_PAGE_CLASS } from './collection-constants'

export type CarouselPage = {
  id: string
  content: ReactNode
}

type CarouselProps = {
  pages: CarouselPage[]
  ariaLabel?: string
  'aria-labelledby'?: string
  className?: string
  showNavigation?: boolean
  showSinglePageNavigation?: boolean
  showPagination?: boolean
  autoPlay?: boolean
  autoPlayInterval?: number
  deferMountPages?: boolean
  pauseWhenOffscreen?: boolean
}

type NavButtonProps = {
  disabled: boolean
  label: string
  onClick: () => void
  iconClassName: string
}

const NavButton = ({ disabled, label, onClick, iconClassName }: NavButtonProps) => (
  <button
    type="button"
    className="flex items-center justify-center rounded-full border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg p-2 shadow-xs backdrop-blur-[5px] transition-all enabled:hover:bg-components-button-secondary-bg-hover disabled:cursor-not-allowed disabled:opacity-50"
    disabled={disabled}
    onClick={onClick}
    aria-label={label}
  >
    <span
      aria-hidden
      className={cn('size-4 text-components-button-secondary-text rtl:rotate-180', iconClassName)}
    />
  </button>
)

type CarouselControlsProps = {
  showSinglePageNavigation: boolean
  showPagination: boolean
  selectedIndex: number
  scrollNext: () => void
  scrollPrev: () => void
  scrollSnaps: number[]
  scrollTo: (index: number) => void
}

const CarouselControls = ({
  showSinglePageNavigation,
  showPagination,
  selectedIndex,
  scrollNext,
  scrollPrev,
  scrollSnaps,
  scrollTo,
}: CarouselControlsProps) => {
  const { t } = useTranslation(['plugin'])
  const paginationItems = scrollSnaps.map((snap, index) => ({
    id: `${snap}-${index}`,
    snap,
  }))
  const totalPages = scrollSnaps.length

  if (totalPages === 0 || (totalPages === 1 && !showSinglePageNavigation)) return null

  return (
    <div className="absolute inset-e-0 -top-10 flex items-center gap-3">
      {showPagination && (
        <div className={cn(styles.pagination, 'flex items-center gap-1')}>
          {paginationItems.map((item, index) => (
            <button
              key={item.id}
              type="button"
              aria-current={selectedIndex === index ? 'page' : undefined}
              className={cn(
                'size-1.25 rounded-full transition-all',
                selectedIndex === index
                  ? 'w-4 bg-components-button-primary-bg'
                  : 'bg-components-button-secondary-border hover:bg-components-button-secondary-border-hover',
              )}
              onClick={() => scrollTo(index)}
              aria-label={t(($) => $['marketplace.carousel.goToPage'], {
                ns: 'plugin',
                page: index + 1,
              })}
            />
          ))}
        </div>
      )}
      <div className="flex items-center gap-1">
        <NavButton
          disabled={totalPages <= 1}
          label={t(($) => $['marketplace.carousel.scrollPrevious'], { ns: 'plugin' })}
          onClick={scrollPrev}
          iconClassName="i-ri-arrow-left-s-line"
        />
        <NavButton
          disabled={totalPages <= 1}
          label={t(($) => $['marketplace.carousel.scrollNext'], { ns: 'plugin' })}
          onClick={scrollNext}
          iconClassName="i-ri-arrow-right-s-line"
        />
      </div>
    </div>
  )
}

const normalizePageIndex = (index: number, pageCount: number) =>
  ((index % pageCount) + pageCount) % pageCount

const EMPTY_SCROLL_SNAPS: number[] = []
const getFalseSnapshot = () => false
const getZeroSnapshot = () => 0
const getEmptyScrollSnaps = () => EMPTY_SCROLL_SNAPS

const areNumberArraysEqual = (a: number[], b: number[]) =>
  a.length === b.length && a.every((value, index) => value === b[index])

const getPageWindowIds = (pages: CarouselPage[], centerIndex: number) => {
  if (!pages.length) return []

  return [-1, 0, 1].map(
    (offset) => pages[normalizePageIndex(centerIndex + offset, pages.length)]!.id,
  )
}

const Carousel = ({
  pages,
  ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  className,
  showNavigation = true,
  showSinglePageNavigation = false,
  showPagination = true,
  autoPlay = false,
  autoPlayInterval = 5000,
  deferMountPages = false,
  pauseWhenOffscreen = false,
}: CarouselProps) => {
  const direction = useDirection()
  const carouselRootRef = useRef<HTMLDivElement>(null)
  const [isFocusPaused, setIsFocusPaused] = useState(false)
  // Tracked independently of pauseWhenOffscreen so every autoplay path honors
  // prefers-reduced-motion, including the eagerly-playing first collection.
  const shouldTrackReducedMotion = Boolean(autoPlay && !pauseWhenOffscreen)
  const subscribeReducedMotion = useCallback(
    (onStoreChange: () => void) => {
      if (!shouldTrackReducedMotion) return () => {}
      const reducedMotionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)')
      if (!reducedMotionQuery) return () => {}
      reducedMotionQuery.addEventListener('change', onStoreChange)
      return () => reducedMotionQuery.removeEventListener('change', onStoreChange)
    },
    [shouldTrackReducedMotion],
  )
  const getReducedMotionSnapshot = useCallback(
    () =>
      shouldTrackReducedMotion &&
      (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ?? false),
    [shouldTrackReducedMotion],
  )
  const isReducedMotion = useSyncExternalStore(
    subscribeReducedMotion,
    getReducedMotionSnapshot,
    getFalseSnapshot,
  )
  const autoplay = useMemo(() => {
    if (!autoPlay) return undefined

    return emblaAutoplay({
      delay: autoPlayInterval,
      playOnInit: !pauseWhenOffscreen,
      stopOnInteraction: false,
      stopOnMouseEnter: !pauseWhenOffscreen,
    })
  }, [autoPlay, autoPlayInterval, pauseWhenOffscreen])
  const plugins = useMemo(() => (autoplay ? [autoplay] : []), [autoplay])
  const [carouselRef, api] = useEmblaCarousel(
    { align: 'start', containScroll: 'trimSnaps', loop: true, direction },
    plugins,
  )
  const subscribeToEmbla = useCallback(
    (onStoreChange: () => void) => {
      if (!api) return () => {}
      api.on('reInit', onStoreChange)
      api.on('select', onStoreChange)
      return () => {
        api.off('reInit', onStoreChange)
        api.off('select', onStoreChange)
      }
    },
    [api],
  )
  const getSelectedIndexSnapshot = useCallback(() => api?.selectedScrollSnap() ?? 0, [api])
  const selectedIndex = useSyncExternalStore(
    subscribeToEmbla,
    getSelectedIndexSnapshot,
    getZeroSnapshot,
  )
  const getScrollSnapsSnapshot = useMemo(() => {
    let cached = EMPTY_SCROLL_SNAPS
    return () => {
      const next = api?.scrollSnapList() ?? EMPTY_SCROLL_SNAPS
      if (!areNumberArraysEqual(cached, next)) cached = next
      return cached
    }
  }, [api])
  const scrollSnaps = useSyncExternalStore(
    subscribeToEmbla,
    getScrollSnapsSnapshot,
    getEmptyScrollSnaps,
  )
  const [mountedPageIds, setMountedPageIds] = useState(
    () =>
      new Set(
        deferMountPages ? getPageWindowIds(pages, selectedIndex) : pages.map((page) => page.id),
      ),
  )
  const [prevWindowSync, setPrevWindowSync] = useState({ deferMountPages, pages, selectedIndex })
  if (
    prevWindowSync.deferMountPages !== deferMountPages ||
    prevWindowSync.pages !== pages ||
    prevWindowSync.selectedIndex !== selectedIndex
  ) {
    setPrevWindowSync({ deferMountPages, pages, selectedIndex })
    if (deferMountPages && pages.length) {
      const nextWindowIds = getPageWindowIds(pages, selectedIndex)
      if (nextWindowIds.some((pageId) => !mountedPageIds.has(pageId))) {
        setMountedPageIds((currentPageIds) => new Set([...currentPageIds, ...nextWindowIds]))
      }
    }
  }

  const mountPageWindow = useCallback(
    (centerIndex: number) => {
      if (!deferMountPages || !pages.length) return

      const pageIds = getPageWindowIds(pages, centerIndex)
      setMountedPageIds((currentPageIds) => {
        if (pageIds.every((pageId) => currentPageIds.has(pageId))) return currentPageIds

        return new Set([...currentPageIds, ...pageIds])
      })
    },
    [deferMountPages, pages],
  )

  const scheduleScroll = useCallback((scroll: () => void) => {
    window.requestAnimationFrame(scroll)
  }, [])

  const scrollTo = useCallback(
    (index: number) => {
      mountPageWindow(index)
      scheduleScroll(() => api?.scrollTo(index))
    },
    [api, mountPageWindow, scheduleScroll],
  )
  const scrollPrev = useCallback(() => {
    mountPageWindow(selectedIndex - 1)
    scheduleScroll(() => api?.scrollPrev())
  }, [api, mountPageWindow, scheduleScroll, selectedIndex])
  const scrollNext = useCallback(() => {
    mountPageWindow(selectedIndex + 1)
    scheduleScroll(() => api?.scrollNext())
  }, [api, mountPageWindow, scheduleScroll, selectedIndex])

  useEffect(() => {
    if (!autoplay) return

    const carouselRoot = carouselRootRef.current
    if (!carouselRoot) return

    // Once keyboard or assistive-technology focus enters the carousel
    // (including its controls), rotation stays stopped so the content no
    // longer changes underneath the user.
    const handleFocusIn = () => setIsFocusPaused(true)

    carouselRoot.addEventListener('focusin', handleFocusIn)
    return () => carouselRoot.removeEventListener('focusin', handleFocusIn)
  }, [autoplay])

  useEffect(() => {
    if (!autoplay || !api || pauseWhenOffscreen) return

    const syncAutoplay = () => {
      // Autoplay skips its own setup on single-page carousels, so play() would
      // crash inside the plugin; a lone page has nothing to rotate through anyway.
      if (api.scrollSnapList().length <= 1 || isFocusPaused || isReducedMotion) autoplay.stop()
      else autoplay.play()
    }

    syncAutoplay()
    api.on('reInit', syncAutoplay)
    return () => {
      api.off('reInit', syncAutoplay)
    }
  }, [api, autoplay, isFocusPaused, isReducedMotion, pauseWhenOffscreen, scrollSnaps])

  useEffect(() => {
    if (!pauseWhenOffscreen || !autoplay || !api) return

    const carouselRoot = carouselRootRef.current
    if (!carouselRoot) return

    let isInViewport = false
    let isHovered = false
    let isDocumentVisible = document.visibilityState === 'visible'
    const reducedMotionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    let isReducedMotion = reducedMotionQuery?.matches ?? false

    const syncAutoplay = () => {
      const hasMultiplePages = api.scrollSnapList().length > 1

      if (
        hasMultiplePages &&
        isInViewport &&
        isDocumentVisible &&
        !isReducedMotion &&
        !isHovered &&
        !isFocusPaused
      )
        autoplay.play()
      else autoplay.stop()
    }
    const handleVisibilityChange = () => {
      isDocumentVisible = document.visibilityState === 'visible'
      syncAutoplay()
    }
    const handleReducedMotionChange = () => {
      isReducedMotion = reducedMotionQuery?.matches ?? false
      syncAutoplay()
    }
    const handleMouseEnter = () => {
      isHovered = true
      syncAutoplay()
    }
    const handleMouseLeave = () => {
      isHovered = false
      syncAutoplay()
    }

    const observer =
      typeof IntersectionObserver === 'undefined'
        ? undefined
        : new IntersectionObserver(
            ([entry]) => {
              isInViewport = !!entry?.isIntersecting && entry.intersectionRatio >= 0.25
              syncAutoplay()
            },
            {
              root: document.getElementById(MARKETPLACE_CONTAINER_ID),
              threshold: 0.25,
            },
          )

    if (observer) observer.observe(carouselRoot)
    else isInViewport = true

    document.addEventListener('visibilitychange', handleVisibilityChange)
    reducedMotionQuery?.addEventListener('change', handleReducedMotionChange)
    carouselRoot.addEventListener('mouseenter', handleMouseEnter)
    carouselRoot.addEventListener('mouseleave', handleMouseLeave)
    syncAutoplay()

    return () => {
      observer?.disconnect()
      document.removeEventListener('visibilitychange', handleVisibilityChange)
      reducedMotionQuery?.removeEventListener('change', handleReducedMotionChange)
      carouselRoot.removeEventListener('mouseenter', handleMouseEnter)
      carouselRoot.removeEventListener('mouseleave', handleMouseLeave)
      autoplay.stop()
    }
  }, [api, autoplay, isFocusPaused, pauseWhenOffscreen])

  return (
    <div
      ref={carouselRootRef}
      className={cn('relative', className)}
      role="region"
      aria-roledescription="carousel"
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
    >
      {showNavigation && (
        <CarouselControls
          showSinglePageNavigation={showSinglePageNavigation}
          showPagination={showPagination}
          selectedIndex={selectedIndex}
          scrollNext={scrollNext}
          scrollPrev={scrollPrev}
          scrollSnaps={scrollSnaps}
          scrollTo={scrollTo}
        />
      )}
      <div ref={carouselRef} className="overflow-hidden rounded-[inherit]">
        <div className="flex" style={{ columnGap: '12px' }}>
          {pages.map((page, index) => {
            const isMounted = !deferMountPages || mountedPageIds.has(page.id)
            const isCurrent = index === selectedIndex

            return (
              <div
                key={page.id}
                role="group"
                aria-roledescription="slide"
                aria-label={`${index + 1} / ${pages.length}`}
                // Off-screen pages stay mounted for Embla, but must not be
                // reachable through the tab order or the accessibility tree.
                aria-hidden={!isCurrent}
                inert={!isCurrent}
                className={CAROUSEL_PAGE_CLASS}
                data-carousel-page={page.id}
                data-carousel-page-mounted={isMounted ? 'true' : 'false'}
                style={{ scrollSnapAlign: 'start' }}
              >
                {isMounted ? page.content : null}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

export default Carousel
