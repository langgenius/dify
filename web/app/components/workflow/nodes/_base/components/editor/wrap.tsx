'use client'
import type { FC } from 'react'
import * as React from 'react'
import { useLayoutEffect, useRef, useState } from 'react'
import { useStore } from '@/app/components/workflow/store/workflow'

type Props = Readonly<{
  isInNode?: boolean
  isExpand: boolean
  className: string
  style: React.CSSProperties
  children: React.ReactNode
}>

type ExpandedAreaRect = {
  top: number
  left: number
  width: number
  height: number
}

const EXPANDED_AREA_INSET = 8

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

  useLayoutEffect(() => {
    if (!isExpand) return

    const area = wrapRef.current?.closest<HTMLElement>('[data-workflow-node-editor-area]')
    if (!area) return

    const measure = () => {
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
    }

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
  }, [isExpand, panelWidth])

  const activeAreaRect = isExpand ? areaRect : null
  const wrapStyle: React.CSSProperties = (() => {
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

const Main: FC<Props> = ({ isInNode, ...otherProps }: Props) => {
  return isInNode ? <Wrap {...otherProps} /> : <WrapInWebApp {...otherProps} />
}
export default React.memo(Main)
