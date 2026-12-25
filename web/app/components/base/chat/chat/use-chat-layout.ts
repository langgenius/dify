import type { ChatItem } from '../types'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { debounce } from 'es-toolkit/compat'
import { useCallback, useEffect, useRef } from 'react'

type UseChatLayoutOptions = {
  chatList: ChatItem[]
  sidebarCollapseState?: boolean
}

const setStyleValue = (
  element: HTMLElement,
  property: 'paddingBottom' | 'width',
  value: string,
) => {
  if (element.style[property] !== value) element.style[property] = value
}

const getBorderBoxSize = (entry: ResizeObserverEntry) => {
  const borderBox = entry.borderBoxSize?.[0]
  return {
    blockSize: borderBox?.blockSize ?? entry.contentRect.height,
    inlineSize: borderBox?.inlineSize ?? entry.contentRect.width,
  }
}

export const useChatLayout = ({ chatList, sidebarCollapseState }: UseChatLayoutOptions) => {
  const chatContainerRef = useRef<HTMLDivElement>(null)
  const chatContainerInnerRef = useRef<HTMLDivElement>(null)
  const chatFooterRef = useRef<HTMLDivElement>(null)
  const chatFooterInnerRef = useRef<HTMLDivElement>(null)
  const userScrolledRef = useRef(false)
  const isAutoScrollingRef = useRef(false)
  const autoScrollResetFrameRef = useRef<number | null>(null)
  const prevChatLengthRef = useRef<number | undefined>(undefined)
  const prevFirstMessageIdRef = useRef<string | undefined>(undefined)
  const prevSidebarCollapseStateRef = useRef(sidebarCollapseState)
  const resizeObserverFrameRef = useRef<number | null>(null)
  const pendingFooterBlockSizeRef = useRef<number | null>(null)
  const pendingContainerWidthSyncRef = useRef(false)
  const pendingScrollToBottomRef = useRef(false)
  const prevFooterBlockSizeRef = useRef<number | null>(null)
  const prevContainerInlineSizeRef = useRef<number | null>(null)
  const prevInnerInlineSizeRef = useRef<number | null>(null)
  const prevInnerBlockSizeRef = useRef<number | null>(null)
  const sidebarResizeTimeout = useTimeout()

  const chatLength = chatList.length
  const hasMultipleMessages = chatLength > 1
  const firstMessageId = chatList[0]?.id
  const lastMessage = chatList.at(-1)

  const handleScrollToBottom = useCallback(() => {
    const container = chatContainerRef.current
    if (!hasMultipleMessages || !container || userScrolledRef.current) return

    const maxScrollTop = Math.max(0, container.scrollHeight - container.clientHeight)
    const isAtBottom =
      container.scrollTop === container.scrollHeight ||
      (container.scrollTop <= maxScrollTop + 1 && maxScrollTop - container.scrollTop <= 1)
    if (isAtBottom) return

    isAutoScrollingRef.current = true
    container.scrollTop = container.scrollHeight

    if (autoScrollResetFrameRef.current !== null)
      cancelAnimationFrame(autoScrollResetFrameRef.current)

    autoScrollResetFrameRef.current = requestAnimationFrame(() => {
      autoScrollResetFrameRef.current = null
      isAutoScrollingRef.current = false
    })
  }, [hasMultipleMessages])

  const handleWindowResize = useCallback(() => {
    if (chatContainerRef.current && chatFooterRef.current)
      setStyleValue(chatFooterRef.current, 'width', `${chatContainerRef.current.clientWidth}px`)

    if (chatContainerInnerRef.current && chatFooterInnerRef.current)
      setStyleValue(
        chatFooterInnerRef.current,
        'width',
        `${chatContainerInnerRef.current.clientWidth}px`,
      )
  }, [])

  const scheduleResizeObserverUpdate = useCallback(() => {
    if (resizeObserverFrameRef.current !== null) return

    resizeObserverFrameRef.current = requestAnimationFrame(() => {
      resizeObserverFrameRef.current = null

      const footerBlockSize = pendingFooterBlockSizeRef.current
      pendingFooterBlockSizeRef.current = null
      if (footerBlockSize !== null && chatContainerRef.current)
        setStyleValue(chatContainerRef.current, 'paddingBottom', `${footerBlockSize}px`)

      const shouldSyncWidth = pendingContainerWidthSyncRef.current
      pendingContainerWidthSyncRef.current = false
      if (shouldSyncWidth) handleWindowResize()

      const shouldScrollToBottom = pendingScrollToBottomRef.current
      pendingScrollToBottomRef.current = false
      if (shouldScrollToBottom) handleScrollToBottom()
    })
  }, [handleScrollToBottom, handleWindowResize])

  useEffect(() => {
    const animationFrame = requestAnimationFrame(handleWindowResize)
    return () => {
      cancelAnimationFrame(animationFrame)
    }
  }, [handleWindowResize])

  // Reset the manual-scroll guard when starting or switching conversations before auto-scrolling.
  useEffect(() => {
    const chatLengthChanged = prevChatLengthRef.current !== chatLength
    const firstMessageChanged = prevFirstMessageIdRef.current !== firstMessageId
    prevChatLengthRef.current = chatLength
    prevFirstMessageIdRef.current = firstMessageId
    if (
      (chatLength <= 1 && (chatLengthChanged || firstMessageChanged)) ||
      (firstMessageId && firstMessageChanged)
    )
      userScrolledRef.current = false

    if (lastMessage) handleScrollToBottom()
  }, [handleScrollToBottom, chatLength, firstMessageId, lastMessage])

  useEffect(() => {
    const debouncedHandler = debounce(handleWindowResize, 200)
    window.addEventListener('resize', debouncedHandler)

    return () => {
      window.removeEventListener('resize', debouncedHandler)
      debouncedHandler.cancel()
    }
  }, [handleWindowResize])

  useEffect(() => {
    const footerEl = chatFooterRef.current
    const containerEl = chatContainerRef.current
    const innerEl = chatContainerInnerRef.current
    if (!footerEl || !containerEl) return

    const resizeFooterObserver = new ResizeObserver((entries) => {
      let changed = false
      for (const entry of entries) {
        const { blockSize } = getBorderBoxSize(entry)
        if (prevFooterBlockSizeRef.current !== blockSize) {
          prevFooterBlockSizeRef.current = blockSize
          pendingFooterBlockSizeRef.current = blockSize
          pendingScrollToBottomRef.current = true
          changed = true
        }
      }
      if (changed) scheduleResizeObserverUpdate()
    })
    resizeFooterObserver.observe(footerEl)

    const resizeContainerObserver = new ResizeObserver((entries) => {
      let changed = false
      for (const entry of entries) {
        const { inlineSize } = getBorderBoxSize(entry)
        if (prevContainerInlineSizeRef.current !== inlineSize) {
          prevContainerInlineSizeRef.current = inlineSize
          pendingContainerWidthSyncRef.current = true
          changed = true
        }
      }
      if (changed) scheduleResizeObserverUpdate()
    })
    resizeContainerObserver.observe(containerEl)

    let resizeInnerObserver: ResizeObserver | null = null
    if (innerEl) {
      resizeInnerObserver = new ResizeObserver((entries) => {
        let changed = false
        for (const entry of entries) {
          const { blockSize, inlineSize } = getBorderBoxSize(entry)
          if (prevInnerInlineSizeRef.current !== inlineSize) {
            prevInnerInlineSizeRef.current = inlineSize
            pendingContainerWidthSyncRef.current = true
            changed = true
          }
          if (prevInnerBlockSizeRef.current !== blockSize) {
            prevInnerBlockSizeRef.current = blockSize
            pendingScrollToBottomRef.current = true
            changed = true
          }
        }
        if (changed) scheduleResizeObserverUpdate()
      })
      resizeInnerObserver.observe(innerEl)
    }

    return () => {
      if (resizeObserverFrameRef.current !== null) {
        cancelAnimationFrame(resizeObserverFrameRef.current)
        resizeObserverFrameRef.current = null
      }
      if (autoScrollResetFrameRef.current !== null) {
        cancelAnimationFrame(autoScrollResetFrameRef.current)
        autoScrollResetFrameRef.current = null
      }
      resizeFooterObserver.disconnect()
      resizeContainerObserver.disconnect()
      resizeInnerObserver?.disconnect()
    }
  }, [scheduleResizeObserverUpdate])

  useEffect(() => {
    const setUserScrolled = () => {
      const container = chatContainerRef.current
      if (!container) return
      if (isAutoScrollingRef.current) return

      const distanceToBottom = container.scrollHeight - container.clientHeight - container.scrollTop
      const scrollUpThreshold = 100

      userScrolledRef.current = distanceToBottom > scrollUpThreshold
    }

    const container = chatContainerRef.current
    if (!container) return

    container.addEventListener('scroll', setUserScrolled)
    return () => container.removeEventListener('scroll', setUserScrolled)
  }, [])

  useEffect(() => {
    if (prevSidebarCollapseStateRef.current === sidebarCollapseState) return
    prevSidebarCollapseStateRef.current = sidebarCollapseState
    sidebarResizeTimeout.start(200, handleWindowResize)
    return sidebarResizeTimeout.clear
  }, [handleWindowResize, sidebarCollapseState, sidebarResizeTimeout])

  return {
    chatContainerRef,
    chatContainerInnerRef,
    chatFooterRef,
    chatFooterInnerRef,
  }
}
