import type { RefObject } from 'react'
import { throttle } from 'es-toolkit/function'
import { useCallback, useLayoutEffect, useRef, useState } from 'react'

export const ScrollPosition = {
  belowTheWrap: 'belowTheWrap',
  showing: 'showing',
  aboveTheWrap: 'aboveTheWrap',
} as const

export type ScrollPosition = (typeof ScrollPosition)[keyof typeof ScrollPosition]

type Params = {
  wrapElemRef: RefObject<HTMLElement | null>
  nextToStickyELemRef: RefObject<HTMLElement | null>
}
const useStickyScroll = ({ wrapElemRef, nextToStickyELemRef }: Params) => {
  const [scrollPosition, setScrollPosition] = useState<ScrollPosition>(ScrollPosition.belowTheWrap)
  const throttledScrollRef = useRef<(() => void) | null>(null)

  useLayoutEffect(() => {
    const throttledScroll = throttle(() => {
      const wrapDom = wrapElemRef.current
      const stickyDOM = nextToStickyELemRef.current
      if (!wrapDom || !stickyDOM) return
      const { height: wrapHeight, top: wrapTop } = wrapDom.getBoundingClientRect()
      const { top: nextToStickyTop } = stickyDOM.getBoundingClientRect()
      let scrollPositionNew: ScrollPosition

      if (nextToStickyTop - wrapTop >= wrapHeight) scrollPositionNew = ScrollPosition.belowTheWrap
      else if (nextToStickyTop <= wrapTop) scrollPositionNew = ScrollPosition.aboveTheWrap
      else scrollPositionNew = ScrollPosition.showing

      setScrollPosition(scrollPositionNew)
    }, 100)
    throttledScrollRef.current = throttledScroll

    return () => {
      throttledScroll.cancel()
      throttledScrollRef.current = null
    }
  }, [wrapElemRef, nextToStickyELemRef])

  const handleScroll = useCallback(() => {
    throttledScrollRef.current?.()
  }, [])

  return {
    handleScroll,
    scrollPosition,
  }
}

export default useStickyScroll
