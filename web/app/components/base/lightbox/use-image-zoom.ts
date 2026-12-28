import type { MouseEvent, PointerEvent, RefObject } from 'react'
import type { Point, Size } from './zoom'
import { clamp } from 'es-toolkit/math'
import { isEqual } from 'es-toolkit/predicate'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { getFitWidth, getMaxScale, getPresetScale, getWheelFactor, isStrip } from './zoom'

const ZOOM_STEP = 1.5
export const DRAG_THRESHOLD = 4

/** Safari reports a trackpad pinch through these events instead of `wheel` with `ctrlKey`. */
type SafariGestureEvent = UIEvent & { scale: number; clientX: number; clientY: number }

declare global {
  // oxlint-disable-next-line typescript/consistent-type-definitions -- Declaration merging needs an interface.
  interface HTMLElementEventMap {
    gesturestart: SafariGestureEvent
    gesturechange: SafariGestureEvent
  }
}

function getCenter(element: HTMLElement): Point {
  const { left, top, width, height } = element.getBoundingClientRect()
  return { x: left + width / 2, y: top + height / 2 }
}

/**
 * Zoom writes the image's width and leaves panning to the scroll container, so wheel, trackpad and
 * keyboard scrolling stay native.
 */
export function useImageZoom(popupRef: RefObject<HTMLElement | null>, imageKey: string) {
  const scrollerRef = useRef<HTMLDivElement>(null)
  const imageRef = useRef<HTMLImageElement>(null)
  const dragRef = useRef<(Point & { left: number; top: number; moved: boolean }) | null>(null)
  const naturalRef = useRef<Size | null>(null)
  const scaleRef = useRef(1)
  const [zoom, setZoom] = useState({ imageKey, isZoomed: false, isMax: false })
  // Every image mounts its own element, which starts fitted, also when the reader returns to it.
  if (zoom.imageKey !== imageKey) setZoom({ imageKey, isZoomed: false, isMax: false })
  const { isZoomed, isMax } = zoom

  const measure = () => {
    const scroller = scrollerRef.current
    const image = imageRef.current
    if (!scroller || !image?.complete || !image.offsetWidth) return null
    const style = getComputedStyle(scroller)
    const room = {
      width:
        scroller.clientWidth -
        Number.parseFloat(style.paddingLeft) -
        Number.parseFloat(style.paddingRight),
      height:
        scroller.clientHeight -
        Number.parseFloat(style.paddingTop) -
        Number.parseFloat(style.paddingBottom),
    }
    if (!naturalRef.current || !image.style.width) {
      const natural = { width: image.naturalWidth, height: image.naturalHeight }
      // An SVG without dimensions fills the window, while browsers report a default or no size for it.
      const isSizeless = !natural.width || image.offsetWidth > getFitWidth(natural, room) + 1
      naturalRef.current = isSizeless
        ? { width: image.offsetWidth, height: image.offsetHeight }
        : natural
    }
    const natural = naturalRef.current
    const fitWidth = getFitWidth(natural, room)
    return {
      scroller,
      image,
      natural,
      room,
      fitWidth,
      // Read from the element: several wheel events can arrive before React renders.
      scale: image.style.width ? Number.parseFloat(image.style.width) / fitWidth : 1,
    }
  }

  /** Zooms around `point`, or around the middle of the window without one. */
  const zoomTo = (target: number, point: Point | null, animated: boolean) => {
    const current = measure()
    if (!current) return
    const { scroller, image, natural, fitWidth } = current
    const anchor = point ?? getCenter(scroller)
    const max = getMaxScale(natural, fitWidth)
    const clamped = clamp(target, 1, max)
    // Snap only on the way out: a gentle pinch starts with steps smaller than this.
    const next = target < current.scale && clamped < 1.01 ? 1 : clamped
    if (next === current.scale) return

    const before = image.getBoundingClientRect()
    image.getAnimations().forEach((animation) => animation.cancel())
    image.style.width = next === 1 ? '' : `${fitWidth * next}px`
    image.toggleAttribute('data-zoomed', next !== 1)
    const placed = image.getBoundingClientRect()
    scroller.scrollBy(
      placed.left + ((anchor.x - before.left) / before.width) * placed.width - anchor.x,
      placed.top + ((anchor.y - before.top) / before.height) * placed.height - anchor.y,
    )
    scaleRef.current = next
    const state = { imageKey, isZoomed: next !== 1, isMax: next === max }
    setZoom((previous) => (isEqual(previous, state) ? previous : state))

    if (!animated || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const after = image.getBoundingClientRect()
    image.animate(
      [
        {
          transformOrigin: '0 0',
          transform: `translate(${before.left - after.left}px, ${before.top - after.top}px) scale(${before.width / after.width})`,
        },
        { transformOrigin: '0 0', transform: 'none' },
      ],
      { duration: 200, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' },
    )
  }

  const zoomBy = (factor: number, anchor: Point | null, animated: boolean) => {
    const current = measure()
    if (current) zoomTo(current.scale * factor, anchor, animated)
  }

  const zoomToPreset = (anchor: Point, animated: boolean) => {
    const current = measure()
    if (current) zoomTo(getPresetScale(current.natural, current.room), anchor, animated)
  }

  const handleWheel = useEffectEvent((event: WheelEvent) => {
    if (!event.ctrlKey && !event.metaKey) return
    event.preventDefault()
    zoomBy(getWheelFactor(event), { x: event.clientX, y: event.clientY }, false)
  })

  const getScale = useEffectEvent(() => measure()?.scale ?? 1)
  const handlePinch = useEffectEvent((target: number, anchor: Point) =>
    zoomTo(target, anchor, false),
  )
  const handleResize = useEffectEvent(() => {
    if (isZoomed) zoomTo(scaleRef.current, null, false)
  })

  useEffect(() => {
    const popup = popupRef.current
    if (!popup) return
    let pinchStart = 1
    const onWheel = (event: WheelEvent) => handleWheel(event)
    const onGestureStart = (event: SafariGestureEvent) => {
      event.preventDefault()
      pinchStart = getScale()
    }
    const onGestureChange = (event: SafariGestureEvent) => {
      event.preventDefault()
      handlePinch(pinchStart * event.scale, { x: event.clientX, y: event.clientY })
    }
    const onResize = () => handleResize()
    popup.addEventListener('wheel', onWheel, { passive: false })
    popup.addEventListener('gesturestart', onGestureStart)
    popup.addEventListener('gesturechange', onGestureChange)
    window.addEventListener('resize', onResize)
    return () => {
      popup.removeEventListener('wheel', onWheel)
      popup.removeEventListener('gesturestart', onGestureStart)
      popup.removeEventListener('gesturechange', onGestureChange)
      window.removeEventListener('resize', onResize)
    }
  }, [popupRef])

  return {
    scrollerRef,
    imageRef,
    isZoomed,
    canZoomIn: !isMax,
    zoomIn: () => zoomBy(ZOOM_STEP, null, true),
    zoomOut: () => zoomBy(1 / ZOOM_STEP, null, true),
    reset: () => zoomTo(1, null, true),
    /** Opens a strip at its top, already wide enough to read. */
    openStrip: () => {
      const current = measure()
      if (!current || !isStrip(current.natural, current.fitWidth)) return
      const { left, top, width } = current.image.getBoundingClientRect()
      zoomToPreset({ x: left + width / 2, y: top }, false)
    },
    /** Scrolls a zoomed image. Returns false when it has no room to move along that axis. */
    pan: (axis: 'x' | 'y', distance: number) => {
      const scroller = scrollerRef.current
      if (!scroller || !isZoomed) return false
      if (axis === 'x' && scroller.scrollWidth <= scroller.clientWidth) return false
      scroller.scrollBy(axis === 'x' ? { left: distance } : { top: distance })
      return true
    },
    imageHandlers: {
      onClick: (event: MouseEvent) => {
        const dragged = dragRef.current?.moved
        dragRef.current = null
        // The second click of a double click would undo the first.
        if (dragged || event.detail > 1) return
        const anchor = { x: event.clientX, y: event.clientY }
        if (isZoomed) zoomTo(1, anchor, true)
        else zoomToPreset(anchor, true)
      },
      onPointerDown: (event: PointerEvent) => {
        dragRef.current = null
        if (event.pointerType !== 'mouse' || event.button !== 0 || !isZoomed) return
        const scroller = scrollerRef.current
        if (!scroller) return
        dragRef.current = {
          x: event.clientX,
          y: event.clientY,
          left: scroller.scrollLeft,
          top: scroller.scrollTop,
          moved: false,
        }
        event.currentTarget.setPointerCapture(event.pointerId)
      },
      onPointerMove: (event: PointerEvent) => {
        const drag = dragRef.current
        if (!drag || !event.currentTarget.hasPointerCapture(event.pointerId)) return
        const dx = event.clientX - drag.x
        const dy = event.clientY - drag.y
        if (Math.hypot(dx, dy) > DRAG_THRESHOLD) drag.moved = true
        if (drag.moved) scrollerRef.current?.scrollTo(drag.left - dx, drag.top - dy)
      },
    },
  }
}
