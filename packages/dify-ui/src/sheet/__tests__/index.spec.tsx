import * as React from 'react'
import { describe, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { cdp, page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
} from '../../alert-dialog'
import { Button } from '../../button'
import { Dialog, DialogContent, DialogPopup, DialogPortal, DialogTitle } from '../../dialog'
import {
  createSheetHandle,
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '../index'

function getRect(element: Element) {
  return element.getBoundingClientRect()
}

function getBackdrops() {
  return document.querySelectorAll('[role="presentation"][data-open]')
}

function getBackdrop() {
  return getBackdrops()[0] ?? null
}

function getRectWith(element: HTMLElement, attribute: string) {
  element.style.transition = 'none'
  element.setAttribute(attribute, '')
  const rect = getRect(element)
  element.removeAttribute(attribute)
  return rect
}

function getStyleWith(element: HTMLElement, attribute: string) {
  element.style.transition = 'none'
  element.setAttribute(attribute, '')
  const { boxShadow, opacity } = getComputedStyle(element)
  element.removeAttribute(attribute)
  return { boxShadow, opacity }
}

function hasVisibleShadow(boxShadow: string) {
  return (boxShadow.match(/rgba?\([^)]*\)/g) ?? []).some((color) => !/,\s*0\)$/.test(color))
}

function getVeilOpacity(element: Element) {
  return getComputedStyle(element, '::after').opacity
}

/** Brightness of the sheet's own background, and of that background under its veil. */
function getSurfaceBrightness(element: Element) {
  const context = document.createElement('canvas').getContext('2d')!
  const paint = (color: string) => {
    context.fillStyle = color
    context.fillRect(0, 0, 1, 1)
    const [red, green, blue] = context.getImageData(0, 0, 1, 1).data
    return red! + green! + blue!
  }
  return {
    surface: paint(getComputedStyle(element).backgroundColor),
    veiled: paint(getComputedStyle(element, '::after').backgroundColor),
  }
}

function enableAnimations() {
  const flags = globalThis as typeof globalThis & { BASE_UI_ANIMATIONS_DISABLED: boolean }
  const animationsDisabled = flags.BASE_UI_ANIMATIONS_DISABLED
  flags.BASE_UI_ANIMATIONS_DISABLED = false
  onTestFinished(() => {
    flags.BASE_UI_ANIMATIONS_DISABLED = animationsDisabled
  })
}

async function reduceMotion() {
  const emulate = (value: 'reduce' | 'no-preference') =>
    cdp().send('Emulation.setEmulatedMedia', {
      features: [{ name: 'prefers-reduced-motion', value }],
    })
  onTestFinished(async () => {
    await emulate('no-preference')
  })
  await emulate('reduce')
}

async function widenViewport() {
  const { innerWidth, innerHeight } = window
  onTestFinished(() => page.viewport(innerWidth, innerHeight))
  await page.viewport(1280, 720)
}

describe('Sheet', () => {
  describe('Stacking', () => {
    type Layer = { modal?: boolean; side?: 'start' | 'end'; width?: string; open?: boolean }

    const names = ['Order', 'Shipment', 'Carrier']

    function Layers({ layers, index = 0 }: { layers: Layer[]; index?: number }) {
      const layer = layers[index]
      if (!layer) return null
      return (
        <Sheet open={layer.open ?? true} modal={layer.modal ?? true}>
          <SheetContent side={layer.side} className={layer.width}>
            <SheetHeader>
              <SheetTitle>{names[index]}</SheetTitle>
            </SheetHeader>
            <Layers layers={layers} index={index + 1} />
          </SheetContent>
        </Sheet>
      )
    }

    function getSheet(name: string) {
      return page.getByRole('dialog', { name, includeHidden: true }).element() as HTMLElement
    }

    function getHeaderWidth(name: string) {
      return page.getByText(name, { exact: true }).element().parentElement!.offsetWidth
    }

    // How far a sheet reaches past the frontmost one, toward the page.
    function getPeek(name: string, frontName: string, edge: 'left' | 'right' = 'left') {
      const distance = getRect(getSheet(name))[edge] - getRect(getSheet(frontName))[edge]
      return Math.round(edge === 'left' ? -distance : distance)
    }

    function getDepth(name: string) {
      return Number(getSheet(name).style.getPropertyValue('--sheet-depth'))
    }

    it.each([
      { title: 'equal', widths: ['w-100', 'w-100', 'w-100'] },
      { title: 'growing', widths: ['w-80', 'w-100', 'w-140'] },
      { title: 'shrinking', widths: ['w-140', 'w-100', 'w-80'] },
      { title: 'mixed', widths: ['w-100', 'w-160', 'w-150'] },
    ])('should expose an even edge of each sheet with $title widths', async ({ widths }) => {
      await widenViewport()
      await render(<Layers layers={widths.map((width) => ({ width }))} />)

      await expect.poll(() => getPeek('Shipment', 'Carrier')).toBe(14)
      await expect.poll(() => getPeek('Order', 'Carrier')).toBe(28)
      expect(getRect(getSheet('Order')).right).toBeLessThan(getRect(getSheet('Carrier')).right)
    })

    it('should not show the content of a covered sheet at its edge', async () => {
      await widenViewport()
      await render(<Layers layers={[{}, {}, {}]} />)
      await expect.poll(() => getSheet('Order')).toHaveAttribute('data-stacked')
      await expect
        .poll(() => names.flatMap((name) => getSheet(name).getAnimations()).length)
        .toBe(0)

      const getTitleLeft = (name: string) =>
        getRect(page.getByText(name, { exact: true }).element()).left
      expect(getTitleLeft('Order')).toBeGreaterThanOrEqual(getRect(getSheet('Shipment')).left)
      expect(getTitleLeft('Shipment')).toBeGreaterThanOrEqual(getRect(getSheet('Carrier')).left)
    })

    it.each([
      { side: 'end', dir: 'ltr', edge: 'left' },
      { side: 'start', dir: 'ltr', edge: 'right' },
      { side: 'end', dir: 'rtl', edge: 'right' },
      { side: 'start', dir: 'rtl', edge: 'left' },
    ] as const)(
      'should step back into the page from $side in $dir',
      async ({ side, dir, edge }) => {
        await widenViewport()
        document.documentElement.dir = dir
        onTestFinished(() => document.documentElement.removeAttribute('dir'))
        await render(
          <Layers
            layers={[
              { side, width: 'w-140' },
              { side, width: 'w-100' },
            ]}
          />,
        )

        await expect.poll(() => getPeek('Order', 'Shipment', edge)).toBe(14)
        const content = getSheet('Order').firstElementChild!
        expect(
          Math.abs(getRect(content)[edge] - getRect(getSheet('Order'))[edge]),
        ).toBeLessThanOrEqual(1)
      },
    )

    it.each([
      { title: 'M M M', depths: [2, 1, 0] },
      { title: 'M M N', depths: [2, 1, 0] },
      { title: 'M N N', depths: [2, 1, 0] },
      { title: 'N N N', depths: [2, 1, 0] },
      { title: 'M N M', depths: [1, 0, 0] },
      { title: 'N N M', depths: [1, 0, 0] },
      { title: 'N M M', depths: [0, 1, 0] },
      { title: 'N M N', depths: [0, 1, 0] },
    ])('should start a new stack at each backdrop for $title', async ({ title, depths }) => {
      await widenViewport()
      await render(<Layers layers={title.split(' ').map((kind) => ({ modal: kind === 'M' }))} />)

      await expect.poll(() => names.map(getDepth)).toEqual(depths)
    })

    it('should not reflow the content while a sheet above opens and closes', async () => {
      enableAnimations()
      await widenViewport()
      const top = { width: 'w-100' }
      const screen = await render(<Layers layers={[{ width: 'w-140' }]} />)
      const order = getSheet('Order')
      const width = getHeaderWidth('Order')
      const popupWidths = new Set<number>()
      const contentWidths = new Set<number>()
      const sampleUntil = (done: () => boolean) =>
        expect
          .poll(
            () => {
              popupWidths.add(order.offsetWidth)
              contentWidths.add(getHeaderWidth('Order'))
              return done()
            },
            { interval: 16 },
          )
          .toBe(true)

      await screen.rerender(<Layers layers={[{ width: 'w-140' }, top]} />)
      await sampleUntil(() => order.offsetWidth === 400)
      popupWidths.clear()
      await screen.rerender(<Layers layers={[{ width: 'w-140' }, { ...top, open: false }]} />)
      expect(order).not.toHaveAttribute('data-stacked')
      await sampleUntil(() => !order.hasAttribute('data-resizing'))

      expect(popupWidths.size).toBeGreaterThan(2)
      expect([...contentWidths]).toEqual([width])
      expect(order.offsetWidth).toBe(560)
      expect(getComputedStyle(order).translate).toBe('none')
    })

    it('should settle at its own width after the sheet above toggles mid-transition', async () => {
      enableAnimations()
      await widenViewport()
      const layers = (open: boolean) => [{ width: 'w-140' }, { width: 'w-100', open }]
      const screen = await render(<Layers layers={layers(false)} />)
      const order = getSheet('Order')
      const width = getHeaderWidth('Order')

      for (const open of [true, false, true, false]) {
        await screen.rerender(<Layers layers={layers(open)} />)
        await expect.poll(() => order.hasAttribute('data-stacked')).toBe(open)
        expect(getHeaderWidth('Order')).toBe(width)
      }

      await expect.poll(() => order.hasAttribute('data-resizing')).toBe(false)
      expect(order.offsetWidth).toBe(560)
      expect(getHeaderWidth('Order')).toBe(width)
    })

    it('should unwind the stack one sheet at a time', async () => {
      enableAnimations()
      await widenViewport()
      const layers = (openCount: number) =>
        ['w-100', 'w-160', 'w-120'].map((width, index) => ({ width, open: index < openCount }))
      const screen = await render(<Layers layers={layers(3)} />)
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(480)
      await expect.poll(() => getSheet('Shipment').offsetWidth).toBe(480)

      await screen.rerender(<Layers layers={layers(2)} />)
      expect(getSheet('Order').style.getPropertyValue('--sheet-frontmost-width')).toBe('640px')
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(640)
      await expect.poll(() => getSheet('Shipment').offsetWidth).toBe(640)
      await expect.poll(() => getPeek('Order', 'Shipment')).toBe(14)

      await screen.rerender(<Layers layers={layers(1)} />)
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(400)
      await expect.poll(() => getSheet('Order')).not.toHaveAttribute('data-resizing')
    })

    it('should stay stacked when a sibling child sheet closes after another takes over', async () => {
      await widenViewport()
      const renderSiblings = (firstOpen: boolean, secondOpen: boolean) => (
        <Sheet open>
          <SheetContent className="w-140">
            <SheetHeader>
              <SheetTitle>Order</SheetTitle>
            </SheetHeader>
            <Sheet open={firstOpen}>
              <SheetContent className="w-100">
                <SheetHeader>
                  <SheetTitle>Shipment</SheetTitle>
                </SheetHeader>
              </SheetContent>
            </Sheet>
            <Sheet open={secondOpen}>
              <SheetContent className="w-120">
                <SheetHeader>
                  <SheetTitle>Carrier</SheetTitle>
                </SheetHeader>
              </SheetContent>
            </Sheet>
          </SheetContent>
        </Sheet>
      )

      const screen = await render(renderSiblings(true, false))
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(400)
      await expect.poll(() => getPeek('Order', 'Shipment')).toBe(14)

      await screen.rerender(renderSiblings(true, true))
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(480)
      await expect.poll(() => getPeek('Order', 'Carrier')).toBe(14)

      await screen.rerender(renderSiblings(false, true))
      expect(getSheet('Order')).toHaveAttribute('data-stacked')
      expect(getSheet('Order').style.getPropertyValue('--sheet-frontmost-width')).toBe('480px')
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(480)
      await expect.poll(() => getPeek('Order', 'Carrier')).toBe(14)

      await screen.rerender(renderSiblings(false, false))
      await expect.poll(() => getSheet('Order')).not.toHaveAttribute('data-stacked')
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(560)
    })

    it('should keep a fractional content width while covered', async () => {
      await widenViewport()
      const width = 'w-[400.4px]'
      const screen = await render(<Layers layers={[{ width }]} />)
      const getContentWidth = () => getComputedStyle(getSheet('Order').firstElementChild!).width
      const contentWidth = getContentWidth()
      expect(Number.isInteger(Number.parseFloat(contentWidth))).toBe(false)

      await screen.rerender(<Layers layers={[{ width }, {}]} />)
      await expect.poll(() => getSheet('Order')).toHaveAttribute('data-stacked')
      expect(getContentWidth()).toBe(contentWidth)
    })

    it('should step back without moving or resizing visibly when reduced motion is preferred', async () => {
      await reduceMotion()
      await widenViewport()
      await render(<Layers layers={[{ width: 'w-140' }, { width: 'w-100' }]} />)

      await expect.poll(() => getSheet('Order')).toHaveAttribute('data-stacked')
      expect(getComputedStyle(getSheet('Order')).transitionProperty).toBe('opacity')
      expect(getSheet('Order').offsetWidth).toBe(400)
      expect(getPeek('Order', 'Shipment')).toBe(14)
    })

    it('should not animate a width change outside of a stack', async () => {
      await widenViewport()
      const screen = await render(<Layers layers={[{ width: 'w-100' }]} />)
      await screen.rerender(<Layers layers={[{ width: 'w-160' }]} />)
      expect(getSheet('Order').offsetWidth).toBe(640)
    })

    it('should let className restyle the surface and size it to its content', async () => {
      await widenViewport()
      await render(<Layers layers={[{ width: 'w-fit border-0 bg-transparent' }, {}]} />)

      const order = getSheet('Order')
      const style = getComputedStyle(order)
      expect(style.backgroundColor).toBe('rgba(0, 0, 0, 0)')
      expect(style.borderTopWidth).toBe('0px')
      expect(getHeaderWidth('Order')).toBeGreaterThan(0)
      await expect.poll(() => getPeek('Order', 'Shipment')).toBe(14)
    })

    it.each([
      { title: 'a narrow viewport', viewport: 375, width: undefined },
      { title: 'a full-width sheet', viewport: 1280, width: 'w-full' },
    ])('should keep two edges inside the viewport with $title', async ({ viewport, width }) => {
      await widenViewport()
      await page.viewport(viewport, 720)
      await render(<Layers layers={[{}, {}, { width }]} />)

      const getLeft = (name: string) => Math.round(getRect(getSheet(name)).left)
      await expect.poll(() => names.map(getLeft)).toEqual([0, 4, 8])
    })

    it('should follow the frontmost sheet when its width changes', async () => {
      await widenViewport()
      const screen = await render(<Layers layers={[{}, { width: 'w-100' }]} />)
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(400)

      await screen.rerender(<Layers layers={[{}, { width: 'w-160' }]} />)
      await expect.poll(() => getSheet('Order').offsetWidth).toBe(640)
      await expect.poll(() => getPeek('Order', 'Shipment')).toBe(14)
    })

    it('should hand the popup state to a render callback without duplicating it as attributes', async () => {
      await render(
        <Sheet open>
          <SheetContent
            render={(props, state) => (
              <section {...props} data-testid={`nested-${state.nestedDialogOpen}`} />
            )}
          >
            <SheetTitle>Order</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Cancel order</DialogTitle>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      const sheet = page.getByTestId('nested-true')
      await expect.element(sheet).toHaveAttribute('data-nested-dialog-open')
      expect(sheet.element().tagName).toBe('SECTION')
      expect(sheet.element()).not.toHaveAttribute('data-nesteddialogopen')
    })

    it('should stay in place under a sheet on the opposite side', async () => {
      await widenViewport()
      await render(<Layers layers={[{ side: 'end' }, { side: 'start' }]} />)

      await expect.poll(() => getSheet('Order')).toHaveAttribute('data-nested-dialog-open')
      expect(getSheet('Order')).not.toHaveAttribute('data-stacked')
    })

    it('should stay in place under a nested dialog', async () => {
      await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Order</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Cancel order</DialogTitle>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      await expect.poll(() => getSheet('Order')).toHaveAttribute('data-nested-dialog-open')
      expect(getSheet('Order')).not.toHaveAttribute('data-stacked')
    })
  })

  describe('Modality', () => {
    it('should render a backdrop and the modal corner radius by default', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Run details</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Run details' })
      await expect.element(sheet).toHaveAttribute('data-modal')
      await expect.poll(() => getBackdrops().length).toBe(1)
      expect(getComputedStyle(sheet.element()).borderTopLeftRadius).toBe('16px')
    })

    it('should render no backdrop and the non-modal corner radius when modal is false', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Plugin details</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Plugin details' })
      await expect.element(sheet).not.toHaveAttribute('data-modal')
      expect(getBackdrop()).toBeNull()
      expect(getComputedStyle(sheet.element()).borderTopLeftRadius).toBe('12px')
    })

    it('should treat trap-focus as non-modal and render no backdrop', async () => {
      const screen = await render(
        <Sheet open modal="trap-focus">
          <SheetContent>
            <SheetTitle>Version history</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      await expect
        .element(screen.getByRole('dialog', { name: 'Version history' }))
        .not.toHaveAttribute('data-modal')
      expect(getBackdrop()).toBeNull()
    })

    it('should render the backdrop of a modal sheet opened from a non-modal sheet', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Plugin details</SheetTitle>
            <Sheet open>
              <SheetContent>
                <SheetTitle>Endpoint settings</SheetTitle>
              </SheetContent>
            </Sheet>
          </SheetContent>
        </Sheet>,
      )

      await expect
        .element(screen.getByRole('dialog', { name: 'Endpoint settings' }))
        .toHaveAttribute('data-modal')
      await expect.poll(() => getBackdrops().length).toBe(1)
    })

    it('should render the backdrop of an alert dialog opened from a non-modal sheet', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Plugin details</SheetTitle>
            <AlertDialog open>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Remove plugin?</AlertDialogTitle>
                </AlertDialogHeader>
              </AlertDialogContent>
            </AlertDialog>
          </SheetContent>
        </Sheet>,
      )

      await expect
        .element(screen.getByRole('alertdialog', { name: 'Remove plugin?' }))
        .toBeVisible()
      await expect.poll(() => getBackdrops().length).toBe(1)
    })

    it('should keep one backdrop when a modal sheet opens from a dialog over a non-modal sheet', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Plugin details</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Install</DialogTitle>
                <Sheet open>
                  <SheetContent>
                    <SheetTitle>Permissions</SheetTitle>
                  </SheetContent>
                </Sheet>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Permissions' })).toBeVisible()
      await expect.poll(() => getBackdrops().length).toBe(1)
    })

    it('should render the backdrop of a modal sheet opened from a modal DialogPopup', async () => {
      const screen = await render(
        <Dialog open>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Integrations</DialogTitle>
              <Sheet open>
                <SheetContent>
                  <SheetTitle>Create tool</SheetTitle>
                </SheetContent>
              </Sheet>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Create tool' })).toBeVisible()
      await expect.poll(() => getBackdrops().length).toBe(1)
    })

    it('should leave the backdrop to the parent when a modal sheet opens from a modal sheet', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Tool settings</SheetTitle>
            <Sheet open>
              <SheetContent>
                <SheetTitle>Credentials</SheetTitle>
              </SheetContent>
            </Sheet>
          </SheetContent>
        </Sheet>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Credentials' })).toBeVisible()
      await expect.poll(() => getBackdrops().length).toBe(1)
    })

    it('should dim a modal sheet while a nested dialog is open', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Tool settings</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Credentials</DialogTitle>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Tool settings', includeHidden: true })
      await expect.element(sheet).toHaveAttribute('data-nested-dialog-open')
      expect(getComputedStyle(sheet.element(), '::after').content).not.toBe('none')
      await expect.poll(() => getVeilOpacity(sheet.element())).toBe('1')
    })

    it.each(['light', 'dark'])('should darken a dimmed sheet in the %s theme', async (theme) => {
      const previousTheme = document.documentElement.dataset.theme
      onTestFinished(() => {
        if (previousTheme === undefined) delete document.documentElement.dataset.theme
        else document.documentElement.dataset.theme = previousTheme
      })
      document.documentElement.dataset.theme = theme
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Tool settings</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Credentials</DialogTitle>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Tool settings', includeHidden: true })
      await expect.element(sheet).toHaveAttribute('data-nested-dialog-open')
      const { surface, veiled } = getSurfaceBrightness(sheet.element())
      expect(veiled).toBeLessThan(surface)
      expect(getComputedStyle(sheet.element()).borderTopColor).toBe(
        getComputedStyle(sheet.element(), '::after').backgroundColor,
      )
    })

    it('should not dim a non-modal sheet while a nested dialog is open', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Plugin details</SheetTitle>
            <Dialog open>
              <DialogContent>
                <DialogTitle>Install</DialogTitle>
              </DialogContent>
            </Dialog>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Plugin details', includeHidden: true })
      await expect.element(sheet).toHaveAttribute('data-nested-dialog-open')
      expect(getComputedStyle(sheet.element(), '::after').content).toBe('none')
    })

    it('should keep the page behind usable while a non-modal sheet stays open', async () => {
      await widenViewport()
      const onPageAction = vi.fn()
      const screen = await render(
        <React.Fragment>
          <button type="button" onClick={onPageAction}>
            Next row
          </button>
          <Sheet open modal={false} disablePointerDismissal>
            <SheetContent>
              <SheetTitle>Row details</SheetTitle>
            </SheetContent>
          </Sheet>
        </React.Fragment>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Row details' })).toBeVisible()
      await screen.getByRole('button', { name: 'Next row' }).click()

      expect(onPageAction).toHaveBeenCalledTimes(1)
      await expect.element(screen.getByRole('dialog', { name: 'Row details' })).toBeVisible()
    })
  })

  describe('Placement', () => {
    it('should float at the end edge with an inset on every side', async () => {
      await widenViewport()
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>End sheet</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const rect = getRect(screen.getByRole('dialog', { name: 'End sheet' }).element())
      expect(rect.top).toBe(8)
      expect(rect.bottom).toBe(window.innerHeight - 8)
      expect(rect.right).toBe(document.documentElement.clientWidth - 8)
    })

    it('should float at the start edge when side is start', async () => {
      await widenViewport()
      const screen = await render(
        <Sheet open>
          <SheetContent side="start">
            <SheetTitle>Start sheet</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const rect = getRect(screen.getByRole('dialog', { name: 'Start sheet' }).element())
      expect(rect.left).toBe(8)
    })

    it('should dock the end edge to the left in a right-to-left document', async () => {
      await widenViewport()
      document.documentElement.dir = 'rtl'
      onTestFinished(() => document.documentElement.removeAttribute('dir'))
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>RTL sheet</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const rect = getRect(screen.getByRole('dialog', { name: 'RTL sheet' }).element())
      expect(rect.left).toBe(8)
    })
  })

  describe('Motion', () => {
    it.each([
      { name: 'end side, left-to-right', side: 'end', dir: 'ltr', offscreen: 'right' },
      { name: 'start side, left-to-right', side: 'start', dir: 'ltr', offscreen: 'left' },
      { name: 'end side, right-to-left', side: 'end', dir: 'rtl', offscreen: 'left' },
      { name: 'start side, right-to-left', side: 'start', dir: 'rtl', offscreen: 'right' },
    ] as const)(
      'should enter from and leave toward its edge entirely ($name)',
      async ({ side, dir, offscreen }) => {
        await widenViewport()
        document.documentElement.dir = dir
        onTestFinished(() => document.documentElement.removeAttribute('dir'))
        const screen = await render(
          <Sheet open>
            <SheetContent side={side}>
              <SheetTitle>Moving sheet</SheetTitle>
            </SheetContent>
          </Sheet>,
        )

        const sheet = screen.getByRole('dialog', { name: 'Moving sheet' }).element() as HTMLElement
        const viewportWidth = document.documentElement.clientWidth
        await expect.poll(() => hasVisibleShadow(getComputedStyle(sheet).boxShadow)).toBe(true)
        for (const attribute of ['data-starting-style', 'data-ending-style']) {
          const rect = getRectWith(sheet, attribute)
          expect(hasVisibleShadow(getStyleWith(sheet, attribute).boxShadow), attribute).toBe(false)
          const distancePastEdge = offscreen === 'right' ? rect.left - viewportWidth : -rect.right
          expect(distancePastEdge, attribute).toBeGreaterThanOrEqual(0)
          expect(distancePastEdge, attribute).toBeLessThanOrEqual(16)
          expect(document.documentElement.scrollWidth, attribute).toBeLessThanOrEqual(
            window.innerWidth,
          )
        }
      },
    )

    it('should share its transition duration and easing with the backdrop', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Synced sheet</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Synced sheet' }).element()
      await expect.poll(() => getBackdrop()).not.toBeNull()
      const backdrop = getBackdrop()!

      const sheetStyle = getComputedStyle(sheet)
      const backdropStyle = getComputedStyle(backdrop)

      expect(sheetStyle.transitionDuration).not.toBe('0s')
      expect(backdropStyle.transitionDuration).toBe(sheetStyle.transitionDuration)
      expect(backdropStyle.transitionTimingFunction).toBe(sheetStyle.transitionTimingFunction)
    })

    it('should fade in place without sliding when reduced motion is preferred', async () => {
      await reduceMotion()
      await widenViewport()
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetTitle>Calm sheet</SheetTitle>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Calm sheet' }).element() as HTMLElement
      await expect.poll(() => getBackdrop()).not.toBeNull()
      const sheetStyle = getComputedStyle(sheet)
      const backdropStyle = getComputedStyle(getBackdrop()!)
      expect(sheetStyle.transitionProperty).toBe('opacity')
      expect(sheetStyle.transitionDuration).toBe('0.15s')
      expect(backdropStyle.transitionDuration).toBe(sheetStyle.transitionDuration)
      expect(backdropStyle.transitionTimingFunction).toBe(sheetStyle.transitionTimingFunction)

      const restingLeft = getRect(sheet).left
      for (const attribute of ['data-starting-style', 'data-ending-style']) {
        expect(getRectWith(sheet, attribute).left, attribute).toBe(restingLeft)
        expect(getStyleWith(sheet, attribute).opacity, attribute).toBe('0')
      }
    })
  })

  describe('Header', () => {
    it('should reserve inline-end space in the header only when it holds the close button', async () => {
      const screen = await render(
        <React.Fragment>
          <Sheet open modal={false}>
            <SheetContent>
              <SheetHeader data-testid="with-close">
                <SheetTitle>With close</SheetTitle>
                <SheetHeaderCloseButton aria-label="Close sheet" />
              </SheetHeader>
            </SheetContent>
          </Sheet>
          <Sheet open modal={false}>
            <SheetContent side="start">
              <SheetHeader data-testid="without-close">
                <SheetTitle>Without close</SheetTitle>
              </SheetHeader>
            </SheetContent>
          </Sheet>
        </React.Fragment>,
      )

      const withClose = getComputedStyle(screen.getByTestId('with-close').element())
      const withoutClose = getComputedStyle(screen.getByTestId('without-close').element())
      expect(withClose.paddingInlineEnd).toBe('44px')
      expect(withoutClose.paddingInlineEnd).toBe('16px')
    })

    it('should reserve enough height for the header close button when the title is visually hidden', async () => {
      const onBodyClick = vi.fn()
      const screen = await render(
        <Sheet defaultOpen>
          <SheetContent>
            <SheetHeader data-testid="sheet-header">
              <SheetTitle className="sr-only">Sidebar navigation</SheetTitle>
              <SheetHeaderCloseButton aria-label="Close sheet" />
            </SheetHeader>
            <SheetBody data-testid="sheet-body">
              <button type="button" onClick={onBodyClick} className="h-12 w-full">
                Top body action
              </button>
            </SheetBody>
          </SheetContent>
        </Sheet>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Sidebar navigation' })).toBeVisible()

      const headerRect = getRect(screen.getByTestId('sheet-header').element())
      const closeButton = screen.getByRole('button', { name: 'Close sheet' })
      const closeRect = getRect(closeButton.element())
      const bodyRect = getRect(screen.getByTestId('sheet-body').element())

      expect(headerRect.height).toBeGreaterThanOrEqual(42)
      expect(headerRect.height).toBeGreaterThanOrEqual(closeRect.bottom - headerRect.top)
      expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
      expect(headerRect.bottom).toBeLessThanOrEqual(bodyRect.top)

      await closeButton.click({ position: { x: 16, y: 28 } })
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      expect(onBodyClick).not.toHaveBeenCalled()
    })

    it('should keep exact header height for a visible single-line title with a close button', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetHeader data-testid="sheet-header">
              <SheetTitle>Run details</SheetTitle>
              <SheetHeaderCloseButton aria-label="Close sheet" />
            </SheetHeader>
          </SheetContent>
        </Sheet>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Run details' })).toBeVisible()

      const headerRect = getRect(screen.getByTestId('sheet-header').element())
      const closeRect = getRect(screen.getByRole('button', { name: 'Close sheet' }).element())

      expect(headerRect.height).toBe(42)
      expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
    })

    it('should not reserve close-button height when the header has a visually hidden title and no close button', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetHeader data-testid="sheet-header">
              <SheetTitle className="sr-only">Sidebar navigation</SheetTitle>
            </SheetHeader>
          </SheetContent>
        </Sheet>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Sidebar navigation' })).toBeVisible()

      const headerRect = getRect(screen.getByTestId('sheet-header').element())
      expect(headerRect.height).toBe(18)
    })
  })

  describe('User flows', () => {
    it('should open from a trigger, close via the header close button, and restore focus to the trigger', async () => {
      const screen = await render(
        <Sheet>
          <SheetTrigger render={<Button />}>Open settings</SheetTrigger>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Retrieval settings</SheetTitle>
              <SheetDescription>Changes apply to new queries.</SheetDescription>
              <SheetHeaderCloseButton aria-label="Close sheet" />
            </SheetHeader>
            <SheetBody>
              <p>Top K</p>
            </SheetBody>
            <SheetFooter>
              <SheetClose render={<Button />}>Cancel</SheetClose>
              <Button variant="primary">Save</Button>
            </SheetFooter>
          </SheetContent>
        </Sheet>,
      )

      const trigger = screen.getByRole('button', { name: 'Open settings' })
      await trigger.click()
      const sheet = screen.getByRole('dialog', { name: 'Retrieval settings' })
      await expect.element(sheet).toBeVisible()
      await expect.element(sheet).toHaveAccessibleDescription('Changes apply to new queries.')

      await screen.getByRole('button', { name: 'Close sheet' }).click()
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('should open from a detached trigger with the payload of that trigger', async () => {
      const handle = createSheetHandle<{ name: string }>()
      const screen = await render(
        <React.Fragment>
          <SheetTrigger handle={handle} payload={{ name: 'Weather' }}>
            Open Weather
          </SheetTrigger>
          <Sheet handle={handle}>
            {({ payload }) => (
              <SheetContent>
                <SheetTitle>{payload?.name}</SheetTitle>
              </SheetContent>
            )}
          </Sheet>
        </React.Fragment>,
      )

      await screen.getByRole('button', { name: 'Open Weather' }).click()
      await expect.element(screen.getByRole('dialog', { name: 'Weather' })).toBeVisible()
    })

    it('should replace the content in place when another trigger of an open non-modal sheet is activated', async () => {
      await widenViewport()
      const onOpenChange = vi.fn<(open: boolean) => void>()
      const screen = await render(
        <Sheet<string> modal={false} disablePointerDismissal onOpenChange={onOpenChange}>
          {({ payload }) => (
            <React.Fragment>
              <SheetTrigger payload="run-1">Inspect run-1</SheetTrigger>
              <SheetTrigger payload="run-2">Inspect run-2</SheetTrigger>
              <SheetContent>
                <SheetTitle>{payload}</SheetTitle>
              </SheetContent>
            </React.Fragment>
          )}
        </Sheet>,
      )

      await screen.getByRole('button', { name: 'Inspect run-1' }).click()
      await expect.element(screen.getByRole('dialog', { name: 'run-1' })).toBeVisible()
      await screen.getByRole('button', { name: 'Inspect run-2' }).click()

      await expect.element(screen.getByRole('dialog', { name: 'run-2' })).toBeVisible()
      expect(onOpenChange.mock.calls.map(([open]) => open)).not.toContain(false)
    })

    it('should scroll long content inside SheetBody while the sheet keeps its height', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Run log</SheetTitle>
            </SheetHeader>
            <SheetBody role="region" aria-label="Run log entries" tabIndex={0}>
              <ol>
                {Array.from({ length: 80 }, (_, index) => (
                  <li key={index} className="py-2">
                    Step {index + 1}
                  </li>
                ))}
              </ol>
            </SheetBody>
          </SheetContent>
        </Sheet>,
      )

      const sheet = screen.getByRole('dialog', { name: 'Run log' }).element()
      const region = screen.getByRole('region', { name: 'Run log entries' }).element()
      await expect.poll(() => region.scrollHeight > region.clientHeight).toBe(true)
      expect(sheet.scrollHeight).toBe(sheet.clientHeight)
      expect(getRect(sheet).bottom).toBe(window.innerHeight - 8)
    })

    it('should keep scrolling in SheetBody from chaining to the page behind a non-modal sheet', async () => {
      const screen = await render(
        <Sheet open modal={false}>
          <SheetContent>
            <SheetTitle>Row details</SheetTitle>
            <SheetBody role="region" aria-label="Row fields" />
          </SheetContent>
        </Sheet>,
      )

      const region = screen.getByRole('region', { name: 'Row fields' }).element()
      expect(getComputedStyle(region).overscrollBehaviorY).toBe('contain')
    })

    it('should match SheetBody bottom padding and scroll padding to whether SheetFooter is present', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Details</SheetTitle>
            </SheetHeader>
            <form className="flex min-h-0 flex-1 flex-col">
              <SheetBody data-testid="sheet-body">
                <p>Body content</p>
              </SheetBody>
            </form>
            <SheetFooter>
              <Button variant="primary">Save</Button>
            </SheetFooter>
          </SheetContent>
        </Sheet>,
      )

      const bodyWithFooter = getComputedStyle(screen.getByTestId('sheet-body').element())
      expect(bodyWithFooter.paddingTop).toBe('8px')
      expect(bodyWithFooter.paddingBottom).toBe('8px')
      expect(bodyWithFooter.scrollPaddingTop).toBe('8px')
      expect(bodyWithFooter.scrollPaddingBottom).toBe('8px')

      await screen.rerender(
        <Sheet open>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Details</SheetTitle>
            </SheetHeader>
            <form className="flex min-h-0 flex-1 flex-col">
              <SheetBody data-testid="sheet-body">
                <p>Body content</p>
              </SheetBody>
            </form>
          </SheetContent>
        </Sheet>,
      )

      const bodyWithoutFooter = getComputedStyle(screen.getByTestId('sheet-body').element())
      expect(bodyWithoutFooter.paddingTop).toBe('8px')
      expect(bodyWithoutFooter.paddingBottom).toBe('16px')
      expect(bodyWithoutFooter.scrollPaddingTop).toBe('8px')
      expect(bodyWithoutFooter.scrollPaddingBottom).toBe('16px')
    })

    it('should preserve bottom inset when scrolling a deep item into view inside SheetBody', async () => {
      const screen = await render(
        <Sheet open>
          <SheetContent>
            <SheetHeader>
              <SheetTitle>Long details</SheetTitle>
            </SheetHeader>
            <SheetBody data-testid="sheet-body">
              <div className="h-350" />
              <button type="button" data-testid="deep-action">
                Bottom action
              </button>
            </SheetBody>
          </SheetContent>
        </Sheet>,
      )

      const body = screen.getByTestId('sheet-body').element()
      const deepAction = screen.getByTestId('deep-action').element()
      deepAction.scrollIntoView({ block: 'nearest' })

      const bodyRect = getRect(body)
      const actionRect = getRect(deepAction)
      expect(bodyRect.bottom - actionRect.bottom).toBeGreaterThanOrEqual(16)
    })
  })

  describe('accessibility', () => {
    it('should have no violations in light and dark themes when open', async () => {
      await expectA11yThemes({
        render: () => (
          <Sheet defaultOpen>
            <SheetTrigger render={<Button />}>Open settings</SheetTrigger>
            <SheetContent>
              <SheetHeader>
                <SheetTitle>Retrieval settings</SheetTitle>
                <SheetDescription>Changes apply to new queries.</SheetDescription>
                <SheetHeaderCloseButton aria-label="Close sheet" />
              </SheetHeader>
              <SheetBody>
                <p className="system-sm-regular text-text-secondary">Top K and score threshold.</p>
              </SheetBody>
              <SheetFooter>
                <SheetClose render={<Button />}>Cancel</SheetClose>
                <Button variant="primary">Save</Button>
              </SheetFooter>
            </SheetContent>
          </Sheet>
        ),
        play: async ({ screen }) => {
          await expect
            .element(screen.getByRole('dialog', { name: 'Retrieval settings' }))
            .toBeVisible()
        },
      })
    })
  })
})
