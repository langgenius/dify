import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../internal/a11y-test'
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
        .element(screen.getByTestId('scroll-area-root'))
        .toHaveAttribute('data-dify-scroll-area')
      await expect
        .element(screen.getByTestId('scroll-area-viewport'))
        .toHaveAttribute('data-dify-scroll-area-viewport')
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
