import type { ChatItem } from '../../types'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { useLayoutEffect, useRef } from 'react'
import { useChatLayout } from '../use-chat-layout'

type LayoutMetrics = {
  scrollHeight: number
  clientHeight: number
  containerWidth: number
  innerWidth: number
}

type ResizeObserverMockInstance = {
  target: Element | null
  callback: ResizeObserverCallback
  disconnect: ReturnType<typeof vi.fn>
}

const createMessages = (count: number, prefix = 'msg'): ChatItem[] =>
  Array.from({ length: count }, (_, i) => ({
    id: `${prefix}-${i}`,
    isAnswer: i % 2 === 1,
    content: `Message ${i}`,
  }))

const createResizeEntry = (target: Element, inlineSize: number, blockSize: number) =>
  ({
    target,
    borderBoxSize: [{ blockSize, inlineSize }],
    contentRect: { width: inlineSize, height: blockSize },
  }) as unknown as ResizeObserverEntry

function LayoutHarness({
  chatList,
  sidebarCollapseState,
  metrics,
  onScrollTopWrite,
  onFooterWidthWrite,
}: {
  chatList: ChatItem[]
  sidebarCollapseState?: boolean
  metrics: LayoutMetrics
  onScrollTopWrite: (value: number) => void
  onFooterWidthWrite: (value: string) => void
}) {
  const { chatContainerRef, chatContainerInnerRef, chatFooterRef, chatFooterInnerRef } =
    useChatLayout({
      chatList,
      sidebarCollapseState,
    })

  const metricsRef = useRef(metrics)
  const onScrollTopWriteRef = useRef(onScrollTopWrite)
  const onFooterWidthWriteRef = useRef(onFooterWidthWrite)
  useLayoutEffect(() => {
    metricsRef.current = metrics
    onScrollTopWriteRef.current = onScrollTopWrite
    onFooterWidthWriteRef.current = onFooterWidthWrite
  })

  useLayoutEffect(() => {
    const containerEl = chatContainerRef.current
    const innerEl = chatContainerInnerRef.current
    const footerEl = chatFooterRef.current
    if (!containerEl || !innerEl || !footerEl) return

    let scrollTopValue = 0
    Object.defineProperties(containerEl, {
      scrollHeight: { configurable: true, get: () => metricsRef.current.scrollHeight },
      clientHeight: { configurable: true, get: () => metricsRef.current.clientHeight },
      clientWidth: { configurable: true, get: () => metricsRef.current.containerWidth },
      scrollTop: {
        configurable: true,
        get: () => scrollTopValue,
        set: (value: number) => {
          scrollTopValue = value
          onScrollTopWriteRef.current(value)
        },
      },
    })

    Object.defineProperty(innerEl, 'clientWidth', {
      configurable: true,
      get: () => metricsRef.current.innerWidth,
    })

    const originalStyle = footerEl.style
    let widthValue = ''
    Object.defineProperty(footerEl, 'style', {
      configurable: true,
      value: new Proxy(originalStyle, {
        set(target, prop, value) {
          if (prop === 'width') {
            widthValue = String(value)
            onFooterWidthWriteRef.current(widthValue)
          }
          return Reflect.set(target, prop, value)
        },
        get(target, prop) {
          if (prop === 'width') return widthValue
          const res = Reflect.get(target, prop)
          return typeof res === 'function' ? res.bind(target) : res
        },
      }),
    })
  }, [chatContainerInnerRef, chatContainerRef, chatFooterRef])

  return (
    <div>
      <div data-testid="container" ref={chatContainerRef}>
        <div data-testid="container-inner" ref={chatContainerInnerRef} />
      </div>
      <div data-testid="footer" ref={chatFooterRef}>
        <div data-testid="footer-inner" ref={chatFooterInnerRef} />
      </div>
    </div>
  )
}

describe('useChatLayout', () => {
  let rafQueue: FrameRequestCallback[] = []
  let nextRafId = 1
  let observerInstances: ResizeObserverMockInstance[] = []

  const flushRaf = () => {
    const callbacks = rafQueue.splice(0, rafQueue.length)
    callbacks.forEach((cb) => cb(performance.now()))
  }

  beforeEach(() => {
    rafQueue = []
    nextRafId = 1
    observerInstances = []

    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      rafQueue.push(cb)
      return nextRafId++
    })
    vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {})

    class MockResizeObserver {
      callback: ResizeObserverCallback
      target: Element | null = null
      disconnect = vi.fn()
      unobserve = vi.fn()

      constructor(callback: ResizeObserverCallback) {
        this.callback = callback
      }

      observe = vi.fn((target: Element) => {
        this.target = target
        observerInstances.push({
          target,
          callback: this.callback,
          disconnect: this.disconnect,
        })
      })
    }

    vi.stubGlobal('ResizeObserver', MockResizeObserver)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('schedules 0 redundant rAF or handleWindowResize updates on unrelated re-renders and same-width streaming tokens', () => {
    const metrics: LayoutMetrics = {
      scrollHeight: 600,
      clientHeight: 400,
      containerWidth: 720,
      innerWidth: 656,
    }
    const scrollTopWrites: number[] = []
    const footerWidthWrites: string[] = []
    const messages = createMessages(6)

    const { rerender } = render(
      <LayoutHarness
        chatList={messages}
        sidebarCollapseState
        metrics={metrics}
        onScrollTopWrite={(v) => scrollTopWrites.push(v)}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )

    act(() => flushRaf())
    expect(footerWidthWrites).toEqual(['720px'])
    expect(scrollTopWrites).toEqual([600])

    vi.mocked(window.requestAnimationFrame).mockClear()
    scrollTopWrites.length = 0
    footerWidthWrites.length = 0

    // 1. Unrelated re-renders (identical chatList and sidebarCollapseState): 0 rAF and 0 width writes.
    for (let i = 0; i < 5; i++) {
      rerender(
        <LayoutHarness
          chatList={messages}
          sidebarCollapseState
          metrics={metrics}
          onScrollTopWrite={(v) => scrollTopWrites.push(v)}
          onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
        />,
      )
    }
    expect(window.requestAnimationFrame).not.toHaveBeenCalled()
    expect(footerWidthWrites).toEqual([])
    expect(scrollTopWrites).toEqual([])

    // 2. Streaming chunks that grow the last message without changing container width:
    //    auto-scrolls to the new bottom, but NEVER triggers handleWindowResize (0 width writes).
    let currentMessages = messages
    for (let chunk = 1; chunk <= 5; chunk++) {
      metrics.scrollHeight = 600 + chunk * 40
      currentMessages = [
        ...currentMessages.slice(0, -1),
        { ...currentMessages.at(-1)!, content: `Stream chunk ${chunk}` },
      ]
      rerender(
        <LayoutHarness
          chatList={currentMessages}
          sidebarCollapseState
          metrics={metrics}
          onScrollTopWrite={(v) => scrollTopWrites.push(v)}
          onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
        />,
      )
      act(() => flushRaf())
    }

    expect(scrollTopWrites).toEqual([640, 680, 720, 760, 800])
    expect(footerWidthWrites).toEqual([])

    // 3. A streaming chunk that does not expand scrollHeight skips rAF completely.
    vi.mocked(window.requestAnimationFrame).mockClear()
    scrollTopWrites.length = 0
    currentMessages = [
      ...currentMessages.slice(0, -1),
      { ...currentMessages.at(-1)!, content: 'Same height chunk' },
    ]
    rerender(
      <LayoutHarness
        chatList={currentMessages}
        sidebarCollapseState
        metrics={metrics}
        onScrollTopWrite={(v) => scrollTopWrites.push(v)}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )
    expect(window.requestAnimationFrame).not.toHaveBeenCalled()
    expect(scrollTopWrites).toEqual([])
  })

  it('never pulls a manually scrolled user back to bottom and resumes on conversation switch', () => {
    const metrics: LayoutMetrics = {
      scrollHeight: 1000,
      clientHeight: 400,
      containerWidth: 720,
      innerWidth: 656,
    }
    const scrollTopWrites: number[] = []
    const footerWidthWrites: string[] = []
    const messages = createMessages(6)

    const { rerender } = render(
      <LayoutHarness
        chatList={messages}
        sidebarCollapseState
        metrics={metrics}
        onScrollTopWrite={(v) => scrollTopWrites.push(v)}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )

    act(() => flushRaf())
    const containerEl = screen.getByTestId('container')
    const innerEl = screen.getByTestId('container-inner')

    // User manually scrolls up (`distanceToBottom = 1000 - 400 - 100 = 500 > 100`).
    containerEl.scrollTop = 100
    fireEvent.scroll(containerEl)

    vi.mocked(window.requestAnimationFrame).mockClear()
    scrollTopWrites.length = 0
    footerWidthWrites.length = 0

    // Stream 5 chunks and grow inner content ResizeObserver height while user is scrolled up.
    let currentMessages = messages
    const innerObserver = observerInstances.find((o) => o.target === innerEl)
    expect(innerObserver).toBeDefined()

    for (let chunk = 1; chunk <= 5; chunk++) {
      metrics.scrollHeight = 1000 + chunk * 60
      currentMessages = [
        ...currentMessages.slice(0, -1),
        { ...currentMessages.at(-1)!, content: `Chunk ${chunk}` },
      ]
      rerender(
        <LayoutHarness
          chatList={currentMessages}
          sidebarCollapseState
          metrics={metrics}
          onScrollTopWrite={(v) => scrollTopWrites.push(v)}
          onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
        />,
      )
      act(() => {
        innerObserver!.callback(
          [createResizeEntry(innerEl, 656, 1000 + chunk * 60)],
          {} as ResizeObserver,
        )
        flushRaf()
      })
    }

    expect(scrollTopWrites).toEqual([])
    expect(containerEl.scrollTop).toBe(100)
    expect(footerWidthWrites).toEqual([])

    // Switching to another conversation resets userScrolledRef and auto-scrolls to bottom.
    const nextConversation = createMessages(4, 'next')
    metrics.scrollHeight = 900
    rerender(
      <LayoutHarness
        chatList={nextConversation}
        sidebarCollapseState
        metrics={metrics}
        onScrollTopWrite={(v) => scrollTopWrites.push(v)}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )
    act(() => flushRaf())
    expect(scrollTopWrites).toEqual([900])
  })

  it('syncs footer width only when container width or sidebarCollapseState changes', () => {
    vi.useFakeTimers()
    const metrics: LayoutMetrics = {
      scrollHeight: 600,
      clientHeight: 400,
      containerWidth: 720,
      innerWidth: 656,
    }
    const footerWidthWrites: string[] = []
    const messages = createMessages(4)

    const { rerender } = render(
      <LayoutHarness
        chatList={messages}
        sidebarCollapseState
        metrics={metrics}
        onScrollTopWrite={() => {}}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )

    act(() => flushRaf())
    expect(footerWidthWrites).toEqual(['720px'])
    footerWidthWrites.length = 0

    // ResizeObserver container width change triggers width sync.
    const containerEl = screen.getByTestId('container')
    const containerObserver = observerInstances.find((o) => o.target === containerEl)
    expect(containerObserver).toBeDefined()

    metrics.containerWidth = 540
    metrics.innerWidth = 476
    act(() => {
      containerObserver!.callback([createResizeEntry(containerEl, 540, 400)], {} as ResizeObserver)
      flushRaf()
    })
    expect(footerWidthWrites).toEqual(['540px'])
    footerWidthWrites.length = 0

    // sidebarCollapseState change schedules debounced width sync after 200ms.
    metrics.containerWidth = 680
    metrics.innerWidth = 616
    rerender(
      <LayoutHarness
        chatList={messages}
        sidebarCollapseState={false}
        metrics={metrics}
        onScrollTopWrite={() => {}}
        onFooterWidthWrite={(v) => footerWidthWrites.push(v)}
      />,
    )
    expect(footerWidthWrites).toEqual([])
    act(() => {
      vi.advanceTimersByTime(200)
    })
    expect(footerWidthWrites).toEqual(['680px'])
  })
})
