import type { CSSProperties, ReactNode } from 'react'
import { memo, useCallback, useLayoutEffect, useRef, useState } from 'react'
import { useStore } from '@/app/components/workflow/store/workflow'

type Props = {
  isInNode?: boolean
  isExpand: boolean
  className: string
  style: CSSProperties
  children: ReactNode
}

type ExpandedAreaRect = {
  top: number
  left: number
  width: number
  height: number
}

const EXPANDED_AREA_INSET = 8

const getEditorArea = (element: HTMLElement | null) =>
  element?.closest<HTMLElement>('[data-workflow-node-editor-area]')

// It doesn't has workflow store
const WrapInWebApp = ({ className, style, children }: Props) => {
  return (
    <div className={className} style={style}>
      {children}
    </div>
  )
}

const Wrap = ({ className, style, isExpand, children }: Props) => {
  const panelWidth = useStore((state) => state.panelWidth)
  const wrapRef = useRef<HTMLDivElement>(null)
  const [areaRect, setAreaRect] = useState<ExpandedAreaRect | null>(null)

  const measuredPanelWidthRef = useRef(panelWidth)

  const measure = useCallback(() => {
    const area = getEditorArea(wrapRef.current)
    if (!area) return

    const rect = area.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) {
      setAreaRect(null)
      return
    }
    const next: ExpandedAreaRect = {
      top: rect.top + EXPANDED_AREA_INSET,
      left: rect.left + EXPANDED_AREA_INSET,
      width: Math.max(0, rect.width - EXPANDED_AREA_INSET * 2),
      height: Math.max(0, rect.height - EXPANDED_AREA_INSET * 2),
    }
    setAreaRect((prev) =>
      prev &&
      prev.top === next.top &&
      prev.left === next.left &&
      prev.width === next.width &&
      prev.height === next.height
        ? prev
        : next,
    )
  }, [])

  useLayoutEffect(() => {
    if (!isExpand) return

    const area = getEditorArea(wrapRef.current)
    if (!area) return

    measure()
    const resizeObserver =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    resizeObserver?.observe(area)
    const workflowContainer = area.closest<HTMLElement>('#workflow-container')
    if (workflowContainer) resizeObserver?.observe(workflowContainer)
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', measure, true)

    return () => {
      resizeObserver?.disconnect()
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', measure, true)
    }
  }, [isExpand, measure])

  // Resizing the panel moves the area, so measure again before paint.
  useLayoutEffect(() => {
    if (measuredPanelWidthRef.current === panelWidth) return
    measuredPanelWidthRef.current = panelWidth
    if (isExpand) measure()
  }, [isExpand, measure, panelWidth])

  const activeAreaRect = isExpand ? areaRect : null
  const wrapStyle: CSSProperties = (() => {
    if (isExpand) {
      if (activeAreaRect) {
        return {
          ...style,
          top: activeAreaRect.top,
          left: activeAreaRect.left,
          right: 'auto',
          bottom: 'auto',
          width: activeAreaRect.width,
          height: activeAreaRect.height,
        }
      }
      return {
        ...style,
        width: panelWidth - 1,
      }
    }
    return style
  })()

  return (
    <div ref={wrapRef} className={className} style={wrapStyle}>
      {children}
    </div>
  )
}

const Main = ({ isInNode, ...otherProps }: Props) => {
  return isInNode ? <Wrap {...otherProps} /> : <WrapInWebApp {...otherProps} />
}
export default memo(Main)
