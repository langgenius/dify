import type { BannerResponse } from '@dify/contracts/api/console/explore/types.gen'
import type {
  ComponentProps,
  FocusEvent as ReactFocusEvent,
  ReactNode,
  PointerEvent as ReactPointerEvent,
} from 'react'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { Carousel } from '@/app/components/base/carousel'
import { useCarousel } from '@/app/components/base/carousel/context'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { BannerItem, BannerItemSkeleton } from './banner-item'
import { IndicatorButton } from './indicator-button'

const AUTOPLAY_DELAY = 5000
const CAROUSEL_OPTIONS = {
  container: '[data-banner-carousel-slides]',
  loop: true,
  watchDrag: (_api, event) =>
    !(event.target instanceof Element && event.target.closest('[data-carousel-control]')),
} satisfies NonNullable<ComponentProps<typeof Carousel>['opts']>
const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)'
const getFalseSnapshot = () => false

type CarouselApi = ReturnType<typeof useCarousel>['api']

type BannerCarouselContentProps = {
  banners: BannerResponse[]
  accountId?: string
  language: string
  isPlaying: boolean
  isRotationEnabled: boolean
  onToggleRotation: () => void
  onRotationControlPointerDown: () => void
  onApiChange: (api: NonNullable<CarouselApi>) => void
}

type BannerSlideProps = {
  banner: BannerResponse
  index: number
  isActive: boolean
  accountId?: string
  language: string
}

function BannerSlide({ banner, index, isActive, accountId, language }: BannerSlideProps) {
  const titleId = useId()

  return (
    <Carousel.Item
      data-banner-id={banner.id}
      aria-labelledby={titleId}
      aria-hidden={!isActive}
      inert={!isActive}
    >
      <BannerItem
        banner={banner}
        sort={index + 1}
        language={language}
        accountId={accountId}
        titleId={titleId}
      />
    </Carousel.Item>
  )
}

function BannerCarouselContent({
  banners,
  accountId,
  language,
  isPlaying,
  isRotationEnabled,
  onToggleRotation,
  onRotationControlPointerDown,
  onApiChange,
}: BannerCarouselContentProps) {
  const { t } = useTranslation(['common', 'explore'])
  const { api, selectedIndex } = useCarousel()
  const trackedBannerKeysRef = useRefWithInit(() => new Set<string>())
  const nextIndex = (selectedIndex + 1) % banners.length
  const activeBanner = banners[selectedIndex]
  const trackingKey = accountId && activeBanner ? `${accountId}:${activeBanner.id}` : null

  useEffect(() => {
    if (api) onApiChange(api)
  }, [api, onApiChange])

  const selectBanner = (index: number) => {
    if (!api || index === selectedIndex) return
    api.scrollTo(index)
  }

  useEffect(() => {
    if (!accountId || !activeBanner || !trackingKey) return
    if (trackedBannerKeysRef.current.has(trackingKey)) return

    trackEvent('explore_banner_impression', {
      banner_id: activeBanner.id,
      title: activeBanner.content.title,
      sort: selectedIndex + 1,
      link: activeBanner.link,
      page: 'explore',
      language,
      account_id: accountId,
      event_time: Date.now(),
    })
    trackedBannerKeysRef.current.add(trackingKey)
  }, [accountId, activeBanner, language, selectedIndex, trackingKey, trackedBannerKeysRef])

  const controls =
    banners.length > 1 ? (
      <div
        data-carousel-control
        className="pointer-events-auto flex h-7 min-w-0 shrink-0 items-center gap-2 @min-[996px]/banner:max-w-150 @min-[996px]/banner:min-w-60 @min-[996px]/banner:flex-[1_0_0] @min-[996px]/banner:pe-10"
      >
        <IconButton
          size="md"
          aria-label={t(
            ($) => $[isRotationEnabled ? 'banner.stopRotation' : 'banner.startRotation'],
            { ns: 'explore' },
          )}
          className="shrink-0"
          onPointerDownCapture={onRotationControlPointerDown}
          onClick={onToggleRotation}
        >
          <span
            aria-hidden="true"
            className={
              isRotationEnabled ? 'i-ri-pause-circle-line size-4' : 'i-ri-play-circle-line size-4'
            }
          />
        </IconButton>
        <div
          role="group"
          aria-label={t(($) => $['pagination.pageNumber'], { ns: 'common' })}
          className="flex items-center gap-0.5"
        >
          {banners.map((banner, index) => (
            <IndicatorButton
              key={banner.id}
              index={index}
              label={`${String(index + 1).padStart(2, '0')} ${banner.content.title}`}
              isCurrent={index === selectedIndex}
              isNextSlide={index === nextIndex}
              autoplayDelay={AUTOPLAY_DELAY}
              isPaused={!isPlaying}
              onClick={() => selectBanner(index)}
            />
          ))}
        </div>
        <div className="hidden h-px flex-1 bg-divider-regular @min-[1068px]/banner:block" />
      </div>
    ) : null
  const hasFooter = Boolean(activeBanner?.link || controls)

  return (
    <>
      {hasFooter ? (
        <div className="pointer-events-none absolute inset-s-8 inset-e-4 bottom-6 z-40 flex min-w-0 items-center justify-between gap-4 @min-[720px]/banner:inset-e-64 @min-[996px]/banner:inset-e-60 @min-[996px]/banner:flex-wrap @min-[996px]/banner:justify-start @min-[996px]/banner:gap-1">
          {activeBanner?.link ? (
            <div className="flex min-w-0 items-center gap-1.5 py-1 @min-[996px]/banner:max-w-170 @min-[996px]/banner:min-w-120 @min-[996px]/banner:flex-[1_0_0]">
              <span className="flex size-4 items-center justify-center rounded-full bg-text-accent p-0.5">
                <span
                  className="i-ri-arrow-right-line size-3 text-text-primary-on-surface rtl:rotate-180"
                  aria-hidden="true"
                />
              </span>
              <span className="truncate system-sm-semibold-uppercase text-text-accent">
                {t(($) => $['banner.viewMore'], { ns: 'explore' })}
              </span>
            </div>
          ) : null}
          {controls}
        </div>
      ) : null}

      <Carousel.Content data-banner-carousel-slides aria-live={isPlaying ? 'off' : 'polite'}>
        {banners.map((banner, index) => (
          <BannerSlide
            key={banner.id}
            banner={banner}
            index={index}
            isActive={index === selectedIndex}
            accountId={accountId}
            language={language}
          />
        ))}
      </Carousel.Content>
    </>
  )
}

function setAutoplayPlaying(api: CarouselApi, shouldPlay: boolean) {
  const autoplay = api?.plugins().autoplay
  if (!autoplay || autoplay.isPlaying() === shouldPlay) return

  if (shouldPlay) autoplay.play()
  else autoplay.stop()
}

function BannerLayout({ children }: { children: ReactNode }) {
  return <div className="relative flex w-full flex-col items-start px-8 pb-4">{children}</div>
}

export function BannerSkeleton() {
  return (
    <BannerLayout>
      <div className="@container/banner w-full">
        <BannerItemSkeleton />
      </div>
    </BannerLayout>
  )
}

type BannerProps = {
  banners: BannerResponse[]
}

export function Banner({ banners }: BannerProps) {
  const { t } = useTranslation(['explore'])
  const locale = useLocale()
  const { data: userProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile,
  })
  const [api, setApi] = useState<CarouselApi>()
  const prefersReducedMotion = useMediaQuery(REDUCED_MOTION_QUERY, {})
  const [prevPrefersReducedMotion, setPrevPrefersReducedMotion] = useState(prefersReducedMotion)
  const [explicitRotationEnabled, setExplicitRotationEnabled] = useState<boolean | null>(null)
  if (prevPrefersReducedMotion !== prefersReducedMotion) {
    setPrevPrefersReducedMotion(prefersReducedMotion)
    if (prefersReducedMotion && explicitRotationEnabled !== false) setExplicitRotationEnabled(null)
  }
  const isRotationEnabled = explicitRotationEnabled ?? !prefersReducedMotion
  const isRotationEnabledRef = useRef(isRotationEnabled)
  const isPointerInsideRef = useRef(false)
  const isPointerActivationRef = useRef(false)
  const autoplayStore = useMemo(() => {
    if (!api || banners.length <= 1) {
      return {
        subscribe: () => () => {},
        getSnapshot: getFalseSnapshot,
      }
    }

    let playing = Boolean(api.plugins().autoplay?.isPlaying())
    return {
      subscribe: (onStoreChange: () => void) => {
        const handlePlay = () => {
          if (isRotationEnabledRef.current && !isPointerInsideRef.current) playing = true
          else playing = false
          onStoreChange()
        }
        const handleStop = () => {
          playing = false
          onStoreChange()
        }
        const handleReInit = () => {
          playing = Boolean(api.plugins().autoplay?.isPlaying())
          onStoreChange()
        }
        api.on('autoplay:play', handlePlay)
        api.on('autoplay:stop', handleStop)
        api.on('reInit', handleReInit)
        const currentPlaying = Boolean(api.plugins().autoplay?.isPlaying())
        if (playing !== currentPlaying) {
          playing = currentPlaying
          onStoreChange()
        }
        return () => {
          api.off('autoplay:play', handlePlay)
          api.off('autoplay:stop', handleStop)
          api.off('reInit', handleReInit)
        }
      },
      getSnapshot: () => playing,
    }
  }, [api, banners.length])
  const isPlaying = useSyncExternalStore(
    autoplayStore.subscribe,
    autoplayStore.getSnapshot,
    getFalseSnapshot,
  )
  const [carouselPlugins] = useState(() => [
    Carousel.Plugin.Fade(),
    Carousel.Plugin.Autoplay({
      delay: AUTOPLAY_DELAY,
      playOnInit: false,
      stopOnFocusIn: false,
      stopOnInteraction: true,
      stopOnMouseEnter: false,
    }),
  ])

  const toggleRotation = () => {
    const nextRotationEnabled = !isRotationEnabledRef.current
    isRotationEnabledRef.current = nextRotationEnabled
    setExplicitRotationEnabled(nextRotationEnabled)
    setAutoplayPlaying(api, nextRotationEnabled && !isPointerInsideRef.current)
  }

  const stopRotationForFocus = (event: ReactFocusEvent<HTMLDivElement>) => {
    if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget))
      return
    if (isPointerActivationRef.current) return

    if (!isRotationEnabledRef.current) {
      setExplicitRotationEnabled(false)
      return
    }

    isRotationEnabledRef.current = false
    setExplicitRotationEnabled(false)
    setAutoplayPlaying(api, false)
  }

  const pauseRotationForPointer = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget))
      return

    isPointerInsideRef.current = true
    setAutoplayPlaying(api, false)
  }

  const resumeRotationAfterPointer = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget))
      return

    isPointerActivationRef.current = false
    isPointerInsideRef.current = false
    setAutoplayPlaying(api, isRotationEnabledRef.current)
  }

  const markPointerActivation = () => {
    isPointerActivationRef.current = true
  }

  const clearPointerActivation = () => {
    isPointerActivationRef.current = false
  }

  useEffect(() => {
    isRotationEnabledRef.current = isRotationEnabled
    if (!api || banners.length <= 1) return

    const autoplay = api.plugins().autoplay
    if (!autoplay) return

    const syncPlaybackToIntent = () => {
      setAutoplayPlaying(api, isRotationEnabledRef.current && !isPointerInsideRef.current)
    }
    const handleAutoplayPlay = () => {
      if (!isRotationEnabledRef.current || isPointerInsideRef.current) autoplay.stop()
    }

    api.on('autoplay:play', handleAutoplayPlay)
    api.on('reInit', syncPlaybackToIntent)
    syncPlaybackToIntent()

    return () => {
      api.off('autoplay:play', handleAutoplayPlay)
      api.off('reInit', syncPlaybackToIntent)
    }
  }, [api, banners.length, isRotationEnabled])

  if (banners.length === 0) return null

  return (
    <BannerLayout>
      <Carousel
        opts={CAROUSEL_OPTIONS}
        plugins={carouselPlugins}
        aria-label={t(($) => $['banner.carouselLabel'], { ns: 'explore' })}
        className="@container/banner w-full rounded-2xl"
        onFocusCapture={stopRotationForFocus}
        onPointerOver={pauseRotationForPointer}
        onPointerOut={resumeRotationAfterPointer}
        onPointerUpCapture={clearPointerActivation}
        onPointerCancelCapture={clearPointerActivation}
      >
        <BannerCarouselContent
          banners={banners}
          accountId={userProfile.id}
          language={locale}
          isPlaying={isPlaying}
          isRotationEnabled={isRotationEnabled}
          onToggleRotation={toggleRotation}
          onRotationControlPointerDown={markPointerActivation}
          onApiChange={setApi}
        />
      </Carousel>
    </BannerLayout>
  )
}
