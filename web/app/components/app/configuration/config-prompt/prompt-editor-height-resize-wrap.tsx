'use client'
import type { JSX, MouseEvent as ReactMouseEvent } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { memo, useCallback, useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getKeyboardResizeValue } from '@/app/components/base/resize-handle/keyboard'

type Props = {
  className?: string
  height: number
  minHeight: number
  onHeightChange: (height: number) => void
  children: JSX.Element
  footer?: JSX.Element
  hideResize?: boolean
}

const PromptEditorHeightResizeWrap = ({
  className,
  height,
  minHeight,
  onHeightChange,
  children,
  footer,
  hideResize,
}: Props) => {
  const { t } = useTranslation(['common'])
  const editorId = useId()
  const resizeDescriptionId = useId()
  const didDragRef = useRef(false)
  const [clientY, setClientY] = useState(0)
  const [isResizing, setIsResizing] = useState(false)
  const [prevUserSelectStyle, setPrevUserSelectStyle] = useState(
    () => getComputedStyle(document.body).userSelect,
  )
  const [oldHeight, setOldHeight] = useState(height)

  const handleStartResize = useCallback(
    (e: ReactMouseEvent<HTMLElement>) => {
      didDragRef.current = false
      setClientY(e.clientY)
      setIsResizing(true)
      setOldHeight(height)
      setPrevUserSelectStyle(getComputedStyle(document.body).userSelect)
      document.body.style.userSelect = 'none'
    },
    [height],
  )

  const resizeTimeout = useTimeout()

  const handleStopResize = useEffectEvent(() => {
    resizeTimeout.clear()
    setIsResizing(false)
    document.body.style.userSelect = prevUserSelectStyle
  })

  const applyResize = useEffectEvent((eventClientY: number) => {
    if (!isResizing) return

    const offset = eventClientY - clientY
    let newHeight = oldHeight + offset
    if (newHeight < minHeight) newHeight = minHeight
    onHeightChange(newHeight)
  })

  useEffect(() => {
    if (!isResizing) return

    const handleResize = (event: MouseEvent) => {
      if (event.clientY !== clientY) didDragRef.current = true
      const eventClientY = event.clientY
      resizeTimeout.start(0, () => {
        applyResize(eventClientY)
      })
    }

    document.addEventListener('mousemove', handleResize)
    document.addEventListener('mouseup', handleStopResize)
    return () => {
      document.removeEventListener('mousemove', handleResize)
      document.removeEventListener('mouseup', handleStopResize)
    }
  }, [isResizing, clientY, resizeTimeout])

  return (
    <div className="relative">
      <div
        id={editorId}
        className={cn(className, 'overflow-y-auto')}
        style={{
          height,
        }}
      >
        {children}
      </div>
      {/* resize handler */}
      {footer}
      {!hideResize && (
        <>
          <IconButton
            aria-label={t(($) => $['resize.editor'])}
            aria-controls={editorId}
            aria-describedby={resizeDescriptionId}
            className="group/resize absolute inset-s-0 bottom-0 h-2 w-full cursor-row-resize"
            onMouseDown={handleStartResize}
            onClick={(event) => {
              if (event.detail === 0 || !didDragRef.current) onHeightChange(minHeight)
              didDragRef.current = false
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
              const next = getKeyboardResizeValue(event, {
                side: 'bottom',
                value: height,
                min: minHeight,
              })
              if (next === undefined) return
              event.preventDefault()
              event.stopPropagation()
              onHeightChange(next)
            }}
          >
            <span
              aria-hidden="true"
              className="h-0.75 w-5 rounded-xs bg-state-base-handle group-focus-visible/resize:w-full group-focus-visible/resize:bg-state-accent-solid"
            />
          </IconButton>
          <span id={resizeDescriptionId} className="sr-only" aria-live="polite">
            {t(($) => $['resize.height'], { height: Math.round(height) })}{' '}
            {t(($) => $['resize.editorHelp'])}
          </span>
        </>
      )}
    </div>
  )
}
export default memo(PromptEditorHeightResizeWrap)
