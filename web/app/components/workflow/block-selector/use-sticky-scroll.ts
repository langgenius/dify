import type { RefObject } from 'react'
import { throttle } from 'es-toolkit/function'
import { useEffect, useMemo, useState } from 'react'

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
  const throttledScroll = useMemo(
    () =>
      throttle(() => {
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
      }, 100),
    [wrapElemRef, nextToStickyELemRef],
  )

  useEffect(() => {
    return () => {
      throttledScroll.cancel()
    }
  }, [throttledScroll])

  const handleScroll: () => void = throttledScroll

  return {
    handleScroll,
    scrollPosition,
  }
}

export default useStickyScroll
