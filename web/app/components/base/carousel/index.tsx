import type { ComponentProps, HTMLAttributes, ReactNode, Ref } from 'react'
import type { CarouselApi, CarouselContextValue, CarouselProps } from './context'
import { cn } from '@langgenius/dify-ui/cn'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import Autoplay from 'embla-carousel-autoplay'
import Fade from 'embla-carousel-fade'
import useEmblaCarousel from 'embla-carousel-react'
import { useCallback, useImperativeHandle, useSyncExternalStore } from 'react'
import { CarouselContext, useCarousel } from './context'

const getSelectedIndex = (api: NonNullable<CarouselApi>) => api.selectedScrollSnap()
const getCanScrollPrev = (api: NonNullable<CarouselApi>) => api.canScrollPrev()
const getCanScrollNext = (api: NonNullable<CarouselApi>) => api.canScrollNext()

function useEmblaValue<T>(
  api: CarouselApi,
  getValue: (api: NonNullable<CarouselApi>) => T,
  fallback: T,
): T {
  const subscribe = useCallback(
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
  const getSnapshot = useCallback(() => (api ? getValue(api) : fallback), [api, fallback, getValue])
  return useSyncExternalStore(subscribe, getSnapshot, () => fallback)
}

function Carousel({
  ref,
  orientation = 'horizontal',
  opts,
  plugins,
  className,
  children,
  ...props
}: HTMLAttributes<HTMLDivElement> & CarouselProps & { ref?: Ref<CarouselContextValue> }) {
  const direction = useDirection()
  const [carouselRef, api] = useEmblaCarousel(
    { direction, ...opts, axis: orientation === 'horizontal' ? 'x' : 'y' },
    plugins,
  )
  const selectedIndex = useEmblaValue(api, getSelectedIndex, 0)
  const canScrollPrev = useEmblaValue(api, getCanScrollPrev, false)
  const canScrollNext = useEmblaValue(api, getCanScrollNext, false)

  const scrollPrev = useCallback(() => {
    api?.scrollPrev()
  }, [api])

  const scrollNext = useCallback(() => {
    api?.scrollNext()
  }, [api])

  useImperativeHandle(ref, () => ({
    carouselRef,
    api,
    opts,
    orientation,
    scrollPrev,
    scrollNext,
    selectedIndex,
    canScrollPrev,
    canScrollNext,
  }))

  return (
    <CarouselContext
      value={{
        carouselRef,
        api,
        opts,
        orientation,
        scrollPrev,
        scrollNext,
        selectedIndex,
        canScrollPrev,
        canScrollNext,
      }}
    >
      <div
        ref={carouselRef}
        // onKeyDownCapture={handleKeyDown}
        className={cn('relative overflow-hidden', className)}
        role="region"
        aria-roledescription="carousel"
        {...props}
      >
        {children}
      </div>
    </CarouselContext>
  )
}

function CarouselContent({ ref, className, ...props }: ComponentProps<'div'>) {
  const { orientation } = useCarousel()

  return (
    <div
      ref={ref}
      className={cn('flex', orientation === 'vertical' && 'flex-col', className)}
      {...props}
    />
  )
}

function CarouselItem({ ref, className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      ref={ref}
      role="group"
      aria-roledescription="slide"
      className={cn('min-w-0 shrink-0 grow-0 basis-full', className)}
      {...props}
    />
  )
}

type CarouselActionProps = {
  ref?: Ref<HTMLButtonElement>
  children?: ReactNode
} & Omit<HTMLAttributes<HTMLButtonElement>, 'disabled' | 'onClick'>

function CarouselPrevious({ ref, children, ...props }: CarouselActionProps) {
  const { scrollPrev, canScrollPrev } = useCarousel()

  return (
    <button type="button" ref={ref} {...props} disabled={!canScrollPrev} onClick={scrollPrev}>
      {children}
    </button>
  )
}

function CarouselNext({ ref, children, ...props }: CarouselActionProps) {
  const { scrollNext, canScrollNext } = useCarousel()

  return (
    <button type="button" ref={ref} {...props} disabled={!canScrollNext} onClick={scrollNext}>
      {children}
    </button>
  )
}

function CarouselDot({ ref, children, ...props }: CarouselActionProps) {
  const { api, selectedIndex } = useCarousel()

  return api?.slideNodes().map((_, index) => {
    return (
      <button
        type="button"
        key={index}
        ref={ref}
        {...props}
        data-state={index === selectedIndex ? 'active' : 'inactive'}
        onClick={() => {
          api.scrollTo(index)
        }}
      >
        {children}
      </button>
    )
  })
}

const CarouselPlugins = {
  Autoplay,
  Fade,
}

Carousel.Content = CarouselContent
Carousel.Item = CarouselItem
Carousel.Previous = CarouselPrevious
Carousel.Next = CarouselNext
Carousel.Dot = CarouselDot
Carousel.Plugin = CarouselPlugins

export { Carousel }
