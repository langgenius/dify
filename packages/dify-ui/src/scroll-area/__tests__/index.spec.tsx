import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '../index'

const stubElementMetric = (
  element: HTMLElement,
  property: 'clientHeight' | 'clientWidth' | 'scrollHeight' | 'scrollWidth',
  value: number,
) => {
  const originalDescriptor = Object.getOwnPropertyDescriptor(element, property)

  Object.defineProperty(element, property, {
    configurable: true,
    get: () => value,
  })

  return () => {
    if (originalDescriptor) {
      Object.defineProperty(element, property, originalDescriptor)
      return
    }

    delete (element as Partial<Record<typeof property, number>>)[property]
  }
}

const renderScrollArea = (
  options: {
    contentStyle?: React.CSSProperties
    viewportStyle?: React.CSSProperties
  } = {},
) => {
  return render(
    <ScrollArea className="h-40 w-40" data-testid="scroll-area-root">
      <ScrollAreaViewport data-testid="scroll-area-viewport" style={options.viewportStyle}>
        <ScrollAreaContent data-testid="scroll-area-content" style={options.contentStyle}>
          <div className="h-48 w-48">Scrollable content</div>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar keepMounted data-testid="scroll-area-vertical-scrollbar">
        <ScrollAreaThumb data-testid="scroll-area-vertical-thumb" />
      </ScrollAreaScrollbar>
      <ScrollAreaScrollbar
        keepMounted
        orientation="horizontal"
        data-testid="scroll-area-horizontal-scrollbar"
      >
        <ScrollAreaThumb data-testid="scroll-area-horizontal-thumb" />
      </ScrollAreaScrollbar>
    </ScrollArea>,
  )
}

describe('scroll area', () => {
  describe('Rendering', () => {
    it('should render the compound exports together', async () => {
      const screen = await renderScrollArea()

      await expect.element(screen.getByTestId('scroll-area-root')).toBeInTheDocument()
      await expect.element(screen.getByTestId('scroll-area-viewport')).toBeInTheDocument()
      await expect
        .element(screen.getByTestId('scroll-area-content'))
        .toHaveTextContent('Scrollable content')
      await expect.element(screen.getByTestId('scroll-area-vertical-scrollbar')).toBeInTheDocument()
      await expect.element(screen.getByTestId('scroll-area-vertical-thumb')).toBeInTheDocument()
      await expect
        .element(screen.getByTestId('scroll-area-horizontal-scrollbar'))
        .toBeInTheDocument()
      await expect.element(screen.getByTestId('scroll-area-horizontal-thumb')).toBeInTheDocument()
    })

    it('should keep accessible region semantics on the viewport', async () => {
      const screen = await render(
        <React.Fragment>
          <p id="installed-apps-label">Installed apps</p>
          <ScrollArea className="h-40 w-40" data-testid="scroll-area-root">
            <ScrollAreaViewport
              aria-labelledby="installed-apps-label"

              role="region"
            >
              <ScrollAreaContent>
                <div className="h-48 w-20">Scrollable content</div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar>
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
          </ScrollArea>
        </React.Fragment>,
      )

      const viewport = screen.getByRole('region', { name: 'Installed apps' })

      await expect
        .element(screen.getByTestId('scroll-area-root'))
        .not.toHaveAttribute('role', 'region')
      await expect.element(viewport).toHaveAccessibleName('Installed apps')
      await expect.element(screen.getByText('Scrollable content')).toBeInTheDocument()
    })

    it('should keep scrolling, focus, events, and refs on the viewport', async () => {
      let rootElement: HTMLDivElement | null = null
      let viewportElement: HTMLDivElement | null = null
      let scrollOwner: HTMLDivElement | null = null
      const onScroll = vi.fn((event: React.UIEvent<HTMLDivElement>) => {
        scrollOwner = event.currentTarget
      })

      await render(
        <ScrollArea
          ref={(node) => {
            rootElement = node
          }}
          style={{ height: 100, width: 100 }}
        >
          <ScrollAreaViewport
            ref={(node) => {
              viewportElement = node
            }}
            aria-label="Scrollable results"
            onScroll={onScroll}
            role="region"
            style={{ height: '100%', width: '100%' }}
          >
            <ScrollAreaContent style={{ minWidth: 0 }}>
              <div style={{ height: 200, width: 100 }}>Scrollable content</div>
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar>
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>,
      )

      await vi.waitFor(() => {
        expect(viewportElement).not.toBeNull()
        expect(viewportElement!.scrollHeight).toBeGreaterThan(viewportElement!.clientHeight)
        expect(viewportElement).toHaveAttribute('tabindex', '0')
      })

      viewportElement!.focus()
      expect(document.activeElement).toBe(viewportElement)

      viewportElement!.scrollTop = 40
      await vi.waitFor(() => expect(onScroll).toHaveBeenCalled())

      expect(viewportElement!.scrollTop).toBe(40)
      expect(scrollOwner).toBe(viewportElement)
      expect(rootElement).not.toBe(viewportElement)
      expect(rootElement).not.toHaveAttribute('tabindex')
    })
  })

  describe('Scrollbar', () => {
    it('should apply the vertical orientation data attribute', async () => {
      const screen = await renderScrollArea()

      await expect
        .element(screen.getByTestId('scroll-area-vertical-scrollbar'))
        .toHaveAttribute('data-orientation', 'vertical')
      await expect
        .element(screen.getByTestId('scroll-area-vertical-thumb'))
        .toHaveAttribute('data-orientation', 'vertical')
    })

    it('should apply horizontal orientation data attributes', async () => {
      const screen = await renderScrollArea()

      await expect
        .element(screen.getByTestId('scroll-area-horizontal-scrollbar'))
        .toHaveAttribute('data-orientation', 'horizontal')
      await expect
        .element(screen.getByTestId('scroll-area-horizontal-thumb'))
        .toHaveAttribute('data-orientation', 'horizontal')
    })

    it('should hide scrollbars when idle and reveal them on hover', async () => {
      const screen = await renderScrollArea()
      const viewport = screen.getByTestId('scroll-area-viewport')
      const scrollbar = screen.getByTestId('scroll-area-vertical-scrollbar')
      const thumb = screen.getByTestId('scroll-area-vertical-thumb')

      await vi.waitFor(() => {
        expect(getComputedStyle(scrollbar.element()).opacity).toBe('0')
        expect(getComputedStyle(scrollbar.element()).pointerEvents).toBe('none')
      })

      await userEvent.hover(viewport)
      await expect.element(scrollbar).toHaveAttribute('data-hovering')
      await vi.waitFor(
        () => {
          expect(getComputedStyle(scrollbar.element()).opacity).toBe('1')
          expect(getComputedStyle(scrollbar.element()).pointerEvents).toBe('auto')
        },
        { timeout: 3000 },
      )

      const restingThumbBg = getComputedStyle(thumb.element()).backgroundColor

      await userEvent.hover(scrollbar)
      await vi.waitFor(() => {
        expect(getComputedStyle(thumb.element()).backgroundColor).not.toBe(restingThumbBg)
      })

      await userEvent.pointer({ coords: { x: -1, y: -1 } })
      await expect.element(scrollbar).not.toHaveAttribute('data-hovering')
      await vi.waitFor(
        () => {
          expect(getComputedStyle(scrollbar.element()).opacity).toBe('0')
          expect(getComputedStyle(scrollbar.element()).pointerEvents).toBe('none')
        },
        { timeout: 3000 },
      )
    })

    it('should reveal scrollbars immediately while scrolling without hovering', async () => {
      const screen = await renderScrollArea()
      const viewport = screen.getByTestId('scroll-area-viewport')
      const scrollbar = screen.getByTestId('scroll-area-vertical-scrollbar')
      const thumb = screen.getByTestId('scroll-area-vertical-thumb')

      await expect.element(viewport).toHaveAttribute('tabindex', '0')
      await expect.element(scrollbar).not.toHaveAttribute('data-hovering')
      expect(getComputedStyle(scrollbar.element()).opacity).toBe('0')
      expect(getComputedStyle(scrollbar.element()).transitionDelay).toBe('0s')
      const restingThumbBg = getComputedStyle(thumb.element()).backgroundColor

      viewport.element().focus()
      await userEvent.keyboard('{ArrowDown}')

      await expect.element(scrollbar).not.toHaveAttribute('data-hovering')
      await expect.element(scrollbar).toHaveAttribute('data-scrolling')
      await vi.waitFor(() => {
        expect(getComputedStyle(scrollbar.element()).opacity).toBe('1')
        expect(getComputedStyle(scrollbar.element()).pointerEvents).toBe('auto')
      })
      expect(getComputedStyle(thumb.element()).backgroundColor).toBe(restingThumbBg)
    })

    it('should let callers keep a scrollbar visible via className', async () => {
      const screen = await render(
        <ScrollArea className="h-40 w-40">
          <ScrollAreaViewport>
            <ScrollAreaContent>
              <div className="h-48 w-40">Scrollable content</div>
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar
            keepMounted
            className="pointer-events-auto opacity-100"
            data-testid="persistent-scrollbar"
          >
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>,
      )

      const scrollbar = screen.getByTestId('persistent-scrollbar')
      await expect.element(scrollbar).not.toHaveAttribute('data-hovering')
      await expect.element(scrollbar).not.toHaveAttribute('data-scrolling')
      expect(getComputedStyle(scrollbar.element()).opacity).toBe('1')
      expect(getComputedStyle(scrollbar.element()).pointerEvents).toBe('auto')
    })

    it('should show root focus ring and reveal scrollbars only when the viewport has focus-visible', async () => {
      const screen = await render(
        <div>
          <button type="button" data-testid="before-button">
            Before
          </button>
          <ScrollArea className="h-40 w-40 rounded-xl" data-testid="focus-root">
            <ScrollAreaViewport data-testid="focus-viewport">
              <ScrollAreaContent>
                <div className="h-64 w-64 p-2">
                  <button type="button" data-testid="inside-button">
                    Inside action
                  </button>
                </div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar keepMounted data-testid="focus-vertical-scrollbar">
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
            <ScrollAreaScrollbar
              keepMounted
              orientation="horizontal"
              data-testid="focus-horizontal-scrollbar"
            >
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
          </ScrollArea>
        </div>,
      )

      const beforeButton = screen.getByTestId('before-button')
      const insideButton = screen.getByTestId('inside-button')
      const root = screen.getByTestId('focus-root')
      const viewport = screen.getByTestId('focus-viewport')
      const verticalScrollbar = screen.getByTestId('focus-vertical-scrollbar')
      const horizontalScrollbar = screen.getByTestId('focus-horizontal-scrollbar')

      await expect.element(viewport).toHaveAttribute('tabindex', '0')
      expect(getComputedStyle(root.element(), '::after').borderTopWidth).toBe('0px')
      expect(getComputedStyle(verticalScrollbar.element()).opacity).toBe('0')
      expect(getComputedStyle(verticalScrollbar.element()).pointerEvents).toBe('none')
      expect(getComputedStyle(horizontalScrollbar.element()).opacity).toBe('0')
      expect(getComputedStyle(horizontalScrollbar.element()).pointerEvents).toBe('none')

      ;(beforeButton.element() as HTMLButtonElement).focus()
      await userEvent.tab()

      expect(document.activeElement).toBe(viewport.element())
      expect(viewport.element().matches(':focus-visible')).toBe(true)
      await expect.element(verticalScrollbar).not.toHaveAttribute('data-hovering')
      await expect.element(verticalScrollbar).not.toHaveAttribute('data-scrolling')

      await vi.waitFor(() => {
        const afterStyle = getComputedStyle(root.element(), '::after')
        expect(afterStyle.borderTopWidth).toBe('2px')
        expect(afterStyle.borderTopStyle).toBe('solid')
        expect(afterStyle.borderTopColor).not.toBe('rgba(0, 0, 0, 0)')
        expect(getComputedStyle(verticalScrollbar.element()).opacity).toBe('1')
        expect(getComputedStyle(verticalScrollbar.element()).pointerEvents).toBe('auto')
        expect(getComputedStyle(horizontalScrollbar.element()).opacity).toBe('1')
        expect(getComputedStyle(horizontalScrollbar.element()).pointerEvents).toBe('auto')
      })

      await userEvent.tab()
      expect(document.activeElement).toBe(insideButton.element())
      expect(viewport.element().matches(':focus-visible')).toBe(false)

      await vi.waitFor(() => {
        expect(getComputedStyle(root.element(), '::after').borderTopWidth).toBe('0px')
        expect(getComputedStyle(verticalScrollbar.element()).opacity).toBe('0')
        expect(getComputedStyle(verticalScrollbar.element()).pointerEvents).toBe('none')
        expect(getComputedStyle(horizontalScrollbar.element()).opacity).toBe('0')
        expect(getComputedStyle(horizontalScrollbar.element()).pointerEvents).toBe('none')
      })
    })

    it('should isolate focus-visible ring and scrollbar reveal across nested scroll areas', async () => {
      const screen = await render(
        <div>
          <button type="button" data-testid="nested-before">
            Before
          </button>
          <ScrollArea className="h-48 w-48" data-testid="outer-root">
            <ScrollAreaViewport data-testid="outer-viewport">
              <ScrollAreaContent>
                <div className="h-72 w-48 p-2">
                  <ScrollArea className="h-24 w-32" data-testid="inner-root">
                    <ScrollAreaViewport data-testid="inner-viewport">
                      <ScrollAreaContent>
                        <div className="h-48 w-32">Inner scrollable content</div>
                      </ScrollAreaContent>
                    </ScrollAreaViewport>
                    <ScrollAreaScrollbar keepMounted data-testid="inner-scrollbar">
                      <ScrollAreaThumb />
                    </ScrollAreaScrollbar>
                  </ScrollArea>
                </div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar keepMounted data-testid="outer-scrollbar">
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
          </ScrollArea>
        </div>,
      )

      const beforeButton = screen.getByTestId('nested-before')
      const outerRoot = screen.getByTestId('outer-root')
      const outerViewport = screen.getByTestId('outer-viewport')
      const outerScrollbar = screen.getByTestId('outer-scrollbar')
      const innerRoot = screen.getByTestId('inner-root')
      const innerViewport = screen.getByTestId('inner-viewport')
      const innerScrollbar = screen.getByTestId('inner-scrollbar')

      await expect.element(outerViewport).toHaveAttribute('tabindex', '0')
      await expect.element(innerViewport).toHaveAttribute('tabindex', '0')

      ;(beforeButton.element() as HTMLButtonElement).focus()
      await userEvent.tab()
      expect(document.activeElement).toBe(outerViewport.element())

      await vi.waitFor(() => {
        expect(getComputedStyle(outerRoot.element(), '::after').borderTopWidth).toBe('2px')
        expect(getComputedStyle(outerScrollbar.element()).opacity).toBe('1')
        expect(getComputedStyle(innerRoot.element(), '::after').borderTopWidth).toBe('0px')
        expect(getComputedStyle(innerScrollbar.element()).opacity).toBe('0')
      })

      await userEvent.tab()
      expect(document.activeElement).toBe(innerViewport.element())

      await vi.waitFor(() => {
        expect(getComputedStyle(innerRoot.element(), '::after').borderTopWidth).toBe('2px')
        expect(getComputedStyle(innerScrollbar.element()).opacity).toBe('1')
        expect(getComputedStyle(outerRoot.element(), '::after').borderTopWidth).toBe('0px')
        expect(getComputedStyle(outerScrollbar.element()).opacity).toBe('0')
      })
    })

    it('should expand the thumb hit target to the full 12px track while keeping the 4px visual thumb centered in LTR and RTL', async () => {
      const screen = await render(
        <div className="flex gap-8 p-4">
          <ScrollArea className="h-40 w-40" data-testid="ltr-root">
            <ScrollAreaViewport data-testid="ltr-viewport">
              <ScrollAreaContent>
                <div className="h-96 w-96">LTR scrollable content</div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar keepMounted data-testid="ltr-vertical-scrollbar">
              <ScrollAreaThumb data-testid="ltr-vertical-thumb" />
            </ScrollAreaScrollbar>
            <ScrollAreaScrollbar
              keepMounted
              orientation="horizontal"
              data-testid="ltr-horizontal-scrollbar"
            >
              <ScrollAreaThumb data-testid="ltr-horizontal-thumb" />
            </ScrollAreaScrollbar>
          </ScrollArea>

          <div dir="rtl">
            <ScrollArea className="h-40 w-40" data-testid="rtl-root">
              <ScrollAreaViewport data-testid="rtl-viewport">
                <ScrollAreaContent>
                  <div className="h-96 w-96">RTL scrollable content</div>
                </ScrollAreaContent>
              </ScrollAreaViewport>
              <ScrollAreaScrollbar keepMounted data-testid="rtl-vertical-scrollbar">
                <ScrollAreaThumb data-testid="rtl-vertical-thumb" />
              </ScrollAreaScrollbar>
            </ScrollArea>
          </div>
        </div>,
      )

      const ltrRoot = screen.getByTestId('ltr-root').element()
      const ltrViewport = screen.getByTestId('ltr-viewport')
      const ltrVerticalScrollbar = screen.getByTestId('ltr-vertical-scrollbar').element()
      const ltrVerticalThumb = screen.getByTestId('ltr-vertical-thumb').element()
      const ltrHorizontalScrollbar = screen.getByTestId('ltr-horizontal-scrollbar').element()
      const ltrHorizontalThumb = screen.getByTestId('ltr-horizontal-thumb').element()

      await userEvent.hover(ltrViewport)
      await vi.waitFor(() => {
        expect(getComputedStyle(ltrVerticalScrollbar).pointerEvents).toBe('auto')
        expect(getComputedStyle(ltrHorizontalScrollbar).pointerEvents).toBe('auto')
        expect(ltrVerticalThumb.getBoundingClientRect().height).toBeGreaterThan(0)
        expect(ltrHorizontalThumb.getBoundingClientRect().width).toBeGreaterThan(0)
      })

      const ltrRootRect = ltrRoot.getBoundingClientRect()
      const ltrVBarRect = ltrVerticalScrollbar.getBoundingClientRect()
      const ltrVThumbRect = ltrVerticalThumb.getBoundingClientRect()
      const ltrHBarRect = ltrHorizontalScrollbar.getBoundingClientRect()
      const ltrHThumbRect = ltrHorizontalThumb.getBoundingClientRect()

      // 12px track footprint with visual 4px thumb centered (4px inset from edges).
      expect(ltrVBarRect.width).toBeCloseTo(12, 1)
      expect(ltrRootRect.right - ltrVBarRect.right).toBeCloseTo(0, 1)
      expect(ltrVThumbRect.width).toBeCloseTo(4, 1)
      expect(ltrRootRect.right - ltrVThumbRect.right).toBeCloseTo(4, 1)

      expect(ltrHBarRect.height).toBeCloseTo(12, 1)
      expect(ltrRootRect.bottom - ltrHBarRect.bottom).toBeCloseTo(0, 1)
      expect(ltrHThumbRect.height).toBeCloseTo(4, 1)
      expect(ltrRootRect.bottom - ltrHThumbRect.bottom).toBeCloseTo(4, 1)

      // Hit testing in the 4px padding on both sides of the 4px thumb targets the thumb directly,
      // while points beyond the 12px track stay free for underlying content.
      const expandedVerticalX = ltrRootRect.right - 10
      const verticalThumbCenterY = ltrVThumbRect.top + ltrVThumbRect.height / 2
      expect(document.elementFromPoint(expandedVerticalX, verticalThumbCenterY)).toBe(
        ltrVerticalThumb,
      )
      expect(document.elementFromPoint(ltrRootRect.right - 2, verticalThumbCenterY)).toBe(
        ltrVerticalThumb,
      )
      expect(document.elementFromPoint(ltrRootRect.right - 14, verticalThumbCenterY)).not.toBe(
        ltrVerticalThumb,
      )

      const horizontalThumbCenterX = ltrHThumbRect.left + ltrHThumbRect.width / 2
      expect(document.elementFromPoint(horizontalThumbCenterX, ltrRootRect.bottom - 10)).toBe(
        ltrHorizontalThumb,
      )
      expect(document.elementFromPoint(horizontalThumbCenterX, ltrRootRect.bottom - 2)).toBe(
        ltrHorizontalThumb,
      )
      expect(document.elementFromPoint(horizontalThumbCenterX, ltrRootRect.bottom - 14)).not.toBe(
        ltrHorizontalThumb,
      )

      // Dragging from the expanded thumb hit area scrolls without an initial track jump.
      const startScrollTop = ltrViewport.element().scrollTop
      ltrVerticalThumb.dispatchEvent(
        new PointerEvent('pointerdown', {
          bubbles: true,
          button: 0,
          buttons: 1,
          clientX: expandedVerticalX,
          clientY: verticalThumbCenterY,
          pointerId: 1,
        }),
      )
      expect(ltrViewport.element().scrollTop).toBe(startScrollTop)

      ltrVerticalThumb.dispatchEvent(
        new PointerEvent('pointermove', {
          bubbles: true,
          button: 0,
          buttons: 1,
          clientX: expandedVerticalX,
          clientY: verticalThumbCenterY + 30,
          pointerId: 1,
        }),
      )
      ltrVerticalThumb.dispatchEvent(
        new PointerEvent('pointerup', {
          bubbles: true,
          button: 0,
          buttons: 0,
          clientX: expandedVerticalX,
          clientY: verticalThumbCenterY + 30,
          pointerId: 1,
        }),
      )
      expect(ltrViewport.element().scrollTop).toBeGreaterThan(startScrollTop)

      // RTL mirrors the 12px vertical scrollbar to the left edge with full-track thumb hit area.
      const rtlRoot = screen.getByTestId('rtl-root').element()
      const rtlViewport = screen.getByTestId('rtl-viewport')
      const rtlVerticalScrollbar = screen.getByTestId('rtl-vertical-scrollbar').element()
      const rtlVerticalThumb = screen.getByTestId('rtl-vertical-thumb').element()

      await userEvent.hover(rtlViewport)
      await vi.waitFor(() => {
        expect(getComputedStyle(rtlVerticalScrollbar).pointerEvents).toBe('auto')
        expect(rtlVerticalThumb.getBoundingClientRect().height).toBeGreaterThan(0)
      })

      const rtlRootRect = rtlRoot.getBoundingClientRect()
      const rtlVBarRect = rtlVerticalScrollbar.getBoundingClientRect()
      const rtlVThumbRect = rtlVerticalThumb.getBoundingClientRect()
      const rtlThumbCenterY = rtlVThumbRect.top + rtlVThumbRect.height / 2

      expect(rtlVBarRect.width).toBeCloseTo(12, 1)
      expect(rtlVBarRect.left - rtlRootRect.left).toBeCloseTo(0, 1)
      expect(rtlVThumbRect.width).toBeCloseTo(4, 1)
      expect(rtlVThumbRect.left - rtlRootRect.left).toBeCloseTo(4, 1)
      expect(document.elementFromPoint(rtlRootRect.left + 10, rtlThumbCenterY)).toBe(
        rtlVerticalThumb,
      )
      expect(document.elementFromPoint(rtlRootRect.left + 2, rtlThumbCenterY)).toBe(
        rtlVerticalThumb,
      )
      expect(document.elementFromPoint(rtlRootRect.left + 14, rtlThumbCenterY)).not.toBe(
        rtlVerticalThumb,
      )
    })
  })

  describe('Props', () => {
    it('should let vertical layouts override the content minimum width without important CSS', async () => {
      const screen = await renderScrollArea({ contentStyle: { minWidth: 0 } })
      const content = screen.getByTestId('scroll-area-content').element()

      expect(getComputedStyle(content).minWidth).toBe('0px')
      expect(content.style.getPropertyPriority('min-width')).toBe('')
    })

    it('should let callers constrain a viewport axis without important CSS', async () => {
      const screen = await renderScrollArea({ viewportStyle: { overflowX: 'hidden' } })
      const viewport = screen.getByTestId('scroll-area-viewport').element()

      expect(getComputedStyle(viewport).overflowX).toBe('hidden')
      expect(viewport.style.getPropertyPriority('overflow-x')).toBe('')
    })
  })

  describe('Corner', () => {
    it('should render the corner export when both axes overflow', async () => {
      const restoreViewportMetrics: Array<() => void> = []

      try {
        const screen = await render(
          <ScrollArea className="h-40 w-40" data-testid="scroll-area-root">
            <ScrollAreaViewport
              data-testid="scroll-area-viewport"
              ref={(node) => {
                if (!node || restoreViewportMetrics.length > 0) return

                restoreViewportMetrics.push(
                  stubElementMetric(node, 'clientHeight', 80),
                  stubElementMetric(node, 'clientWidth', 80),
                  stubElementMetric(node, 'scrollHeight', 160),
                  stubElementMetric(node, 'scrollWidth', 160),
                )
              }}
            >
              <ScrollAreaContent data-testid="scroll-area-content">
                <div className="h-48 w-48">Scrollable content</div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar keepMounted data-testid="scroll-area-vertical-scrollbar">
              <ScrollAreaThumb data-testid="scroll-area-vertical-thumb" />
            </ScrollAreaScrollbar>
            <ScrollAreaScrollbar
              keepMounted
              orientation="horizontal"
              data-testid="scroll-area-horizontal-scrollbar"
            >
              <ScrollAreaThumb data-testid="scroll-area-horizontal-thumb" />
            </ScrollAreaScrollbar>
            <ScrollAreaCorner data-testid="scroll-area-corner" />
          </ScrollArea>,
        )

        await vi.waitFor(() => {
          expect(screen.getByTestId('scroll-area-corner').element()).toBeInTheDocument()
        })
      } finally {
        restoreViewportMetrics.splice(0).forEach((restore) => restore())
      }
    })
  })

  describe('accessibility', () => {
    it('has no axe violations across vertical, horizontal, and two-axis scroll areas in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex flex-col gap-4">
          <h3 id="scroll-area-a11y-title" className="system-md-semibold text-text-primary">
            Scrollable notes
          </h3>
          <ScrollArea className="h-32 w-64 rounded-xl">
            <ScrollAreaViewport
              aria-labelledby="scroll-area-a11y-title"
              role="region"
              className="border-[0.5px] border-divider-subtle bg-components-panel-bg"
            >
              <ScrollAreaContent style={{ minWidth: 0 }} className="p-3 text-text-secondary">
                <p>Line 1</p>
                <p>Line 2</p>
                <p>Line 3</p>
                <p>Line 4</p>
                <p>Line 5</p>
                <p>Line 6</p>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar>
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
          </ScrollArea>

          <ScrollArea className="h-24 w-64 rounded-xl">
            <ScrollAreaViewport
              aria-label="Two-axis grid"
              role="region"
              className="border-[0.5px] border-divider-subtle bg-components-panel-bg"
            >
              <ScrollAreaContent className="p-3">
                <div className="h-40 w-96 text-text-secondary">Wide and tall grid content</div>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar>
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
            <ScrollAreaScrollbar orientation="horizontal">
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
            <ScrollAreaCorner />
          </ScrollArea>
        </div>
      ))
    })
  })
})
