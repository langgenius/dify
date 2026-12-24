import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Lightbox, LightboxContent } from '..'

const svg = (width: number, height: number, fill = 'teal') =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="${width}" height="${height}" fill="${fill}" /></svg>`)}`

const dialog = () => page.getByRole('dialog')
const image = () => dialog().getByRole('img')
const button = (name: string) => page.getByRole('button', { name: `common.${name}` })
const rect = () => image().element().getBoundingClientRect()

async function open(...srcs: string[]) {
  await render(
    <Lightbox
      items={srcs.map((src, index) => ({ value: `${index}`, src, name: `image-${index}` }))}
      defaultOpen
    >
      <LightboxContent />
    </Lightbox>,
  )
  await expect.element(image()).toBeVisible()
}

/** Wheel events with a modifier are what browsers send for a trackpad pinch. */
function pinch(x: number, y: number, deltaY: number) {
  const event = new WheelEvent('wheel', {
    clientX: x,
    clientY: y,
    deltaY,
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
  })
  document.elementFromPoint(x, y)!.dispatchEvent(event)
  return event
}

beforeEach(async () => {
  await page.viewport(960, 640)
})

it('zooms in where the image is clicked and fits it again on the next click', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  const point = { x: fitted.width / 4, y: fitted.height / 4 }
  await image().click({ position: point })
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 2)
  expect((fitted.left + point.x - rect().left) / rect().width).toBeCloseTo(0.25, 1)
  expect((fitted.top + point.y - rect().top) / rect().height).toBeCloseTo(0.25, 1)
  await image().click({ position: { x: rect().width / 2, y: rect().height / 2 } })
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width)
})

it('zooms once on a double click', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  await image().dblClick()
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 2)
})

it('keeps the point under a trackpad pinch and the page unzoomed', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  const x = fitted.left + fitted.width * 0.3
  const y = fitted.top + fitted.height * 0.3
  const events = Array.from({ length: 3 }, () => pinch(x, y, -30))
  expect(events.every((event) => event.defaultPrevented)).toBe(true)
  expect(rect().width).toBeCloseTo(fitted.width * Math.exp(0.9), 0)
  expect((x - rect().left) / rect().width).toBeCloseTo(0.3, 1)
  for (let count = 0; count < 12; count++) pinch(x, y, 30)
  expect(rect().width).toBeCloseTo(fitted.width)
  await expect.element(button('operation.zoomOut')).toBeDisabled()
})

it('leaves the wheel to scrolling: nothing when fitted, panning when zoomed', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  await image().wheel({ direction: 'down' })
  expect(rect().width).toBeCloseTo(fitted.width)
  await button('operation.zoomIn').click()
  await button('operation.zoomIn').click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  const zoomed = rect()
  await dialog().wheel({ delta: { y: 50 } })
  await expect.poll(() => rect().top).toBeLessThan(zoomed.top)
  expect(rect().width).toBeCloseTo(zoomed.width)
})

it('pans with a mouse drag without treating its end as a click', async () => {
  await open(svg(1600, 1000))
  await button('operation.zoomIn').click()
  await button('operation.zoomIn').click()
  const zoomed = rect()
  await userEvent.dragAndDrop(dialog(), dialog(), {
    sourcePosition: { x: 480, y: 320 },
    targetPosition: { x: 540, y: 360 },
    steps: 5,
  })
  await expect.poll(() => rect().left).toBeCloseTo(zoomed.left + 60, 0)
  expect(rect().top).toBeCloseTo(zoomed.top + 40, 0)
  expect(rect().width).toBeCloseTo(zoomed.width)
})

it('zooms from the keyboard, and arrows pan while the image is wider than the window', async () => {
  await open(svg(1600, 1000), svg(1600, 1000))
  await expect.element(dialog()).toHaveFocus()
  const fitted = rect()
  await userEvent.keyboard('+')
  await userEvent.keyboard('+')
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 2.25, 0)
  const zoomed = rect()
  await userEvent.keyboard('{ArrowRight}')
  await expect.poll(() => rect().left).toBeCloseTo(zoomed.left - 80, 0)
  await expect.element(page.getByRole('dialog', { name: 'image-0' })).toBeVisible()
  await userEvent.keyboard('0')
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width)
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(page.getByRole('dialog', { name: 'image-1' })).toBeVisible()
})

it('shows the next image fitted after the previous one was zoomed', async () => {
  await open(svg(1600, 1000), svg(1600, 1000, 'red'))
  const fitted = rect()
  await button('operation.zoomIn').click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  await button('lightbox.next').click()
  await expect.element(image()).toBeVisible()
  expect(rect().width).toBeCloseTo(fitted.width)
  await expect.element(button('operation.zoomOut')).toBeDisabled()
})

it('starts fitted again after the reader leaves a zoomed image and returns to it', async () => {
  await open(svg(1600, 1000), svg(1600, 1000))
  const fitted = rect()
  await image().click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  await button('lightbox.next').click()
  await expect.element(page.getByRole('dialog', { name: 'image-1' })).toBeVisible()
  await button('lightbox.previous').click()
  await expect.element(page.getByRole('dialog', { name: 'image-0' })).toBeVisible()
  await expect.element(image()).toBeVisible()
  await expect.element(button('operation.zoomOut')).toBeDisabled()
  expect(rect().width).toBeCloseTo(fitted.width)
  await image().click()
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 2)
})

it('opens a long screenshot at its top, wide enough to read', async () => {
  await open(svg(800, 8000))
  await expect.poll(() => rect().width).toBeCloseTo(800)
  expect(rect().top).toBeGreaterThan(0)
  const { top } = rect()
  await expect.element(dialog()).toHaveFocus()
  await userEvent.keyboard('{PageDown}')
  await expect.poll(() => rect().top).toBeCloseTo(top - 640 * 0.85, 0)
  await userEvent.keyboard('{ArrowUp}')
  await expect.poll(() => rect().top).toBeCloseTo(top - 640 * 0.85 + 80, 0)
})

it('enlarges an SVG that has only a view box', async () => {
  await open(
    `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><rect width="400" height="200" fill="teal" /></svg>')}`,
  )
  const fitted = rect()
  await button('operation.zoomIn').click()
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 1.5, 0)
  await button('operation.zoomIn').click()
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 2.25, 0)
  await button('operation.zoomOut').click()
  await expect.poll(() => rect().width).toBeCloseTo(fitted.width * 1.5, 0)
})

it('adds up the small steps of a gentle pinch', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  for (let count = 0; count < 50; count++) pinch(480, 320, -0.5)
  expect(rect().width).toBeCloseTo(fitted.width * Math.exp(0.25), -1)
})

it('zooms with the gesture events Safari sends for a pinch', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  const gesture = (type: string, scale: number) =>
    image()
      .element()
      .dispatchEvent(
        Object.assign(new UIEvent(type, { bubbles: true, cancelable: true }), {
          scale,
          clientX: 480,
          clientY: 320,
        }),
      )
  gesture('gesturestart', 1)
  gesture('gesturechange', 1.4)
  gesture('gesturechange', 2)
  expect(rect().width).toBeCloseTo(fitted.width * 2, 0)
})

it('keeps the zoom relative to the window when it is resized', async () => {
  await open(svg(1600, 1000))
  await button('operation.zoomIn').click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  await page.viewport(760, 520)
  await expect.poll(() => rect().width).toBeCloseTo((520 - 144) * 1.6 * 1.5, 0)
})

it('keeps its keys after the image is fitted from the keyboard', async () => {
  await open(svg(1600, 1000), svg(1600, 1000))
  await expect.element(dialog()).toHaveFocus()
  await userEvent.keyboard('+')
  await userEvent.keyboard('+')
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  await userEvent.keyboard('{Tab}')
  expect(document.activeElement?.getAttribute('aria-label')).toBe('common.lightbox.previous')
  await userEvent.keyboard('0')
  await expect.element(button('operation.zoomOut')).toBeDisabled()
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(page.getByRole('dialog', { name: 'image-1' })).toBeVisible()
})

it('leaves modified keys to the browser', async () => {
  await open(svg(1600, 1000))
  const fitted = rect()
  for (const modifier of ['ctrlKey', 'metaKey', 'altKey']) {
    const event = new KeyboardEvent('keydown', {
      key: '+',
      bubbles: true,
      cancelable: true,
      [modifier]: true,
    })
    dialog().element().dispatchEvent(event)
    expect(event.defaultPrevented).toBe(false)
  }
  expect(rect().width).toBeCloseTo(fitted.width)
})

it('keeps the zoom when only the signature of the URL changes', async () => {
  const items = (signature: string) => [
    { value: 'a', src: `${svg(1600, 1000)}#${signature}`, name: 'chunk.svg' },
  ]
  const { rerender } = await render(
    <Lightbox items={items('first')} defaultOpen>
      <LightboxContent />
    </Lightbox>,
  )
  await expect.element(image()).toBeVisible()
  await button('operation.zoomIn').click()
  await expect.element(button('operation.zoomOut')).toBeEnabled()
  const zoomed = rect()
  await rerender(
    <Lightbox items={items('second')} defaultOpen>
      <LightboxContent />
    </Lightbox>,
  )
  await expect.element(image()).toHaveAttribute('src', items('second')[0]!.src)
  await (image().element() as HTMLImageElement).decode()
  await expect.element(image()).toBeVisible()
  expect(rect().width).toBeCloseTo(zoomed.width)
})

/** Relative luminance of a colour as it is painted over a white image. */
function luminanceOverWhite(...colors: string[]) {
  const context = document.createElement('canvas').getContext('2d')!
  for (const color of ['white', ...colors]) {
    context.fillStyle = color
    context.fillRect(0, 0, 1, 1)
  }
  const [r, g, b] = Array.from(context.getImageData(0, 0, 1, 1).data, (channel) => {
    const value = channel / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}

it.each(['light', 'dark'])(
  'keeps controls readable over a white image in %s mode',
  async (theme) => {
    onTestFinished(() => {
      document.documentElement.dataset.theme = 'light'
    })
    document.documentElement.dataset.theme = theme
    await open(svg(1600, 1000, 'white'), svg(1600, 1000))
    for (let count = 0; count < 3; count++) await button('operation.zoomIn').click()
    await expect.poll(() => rect().right).toBeGreaterThan(960)
    for (const name of [
      'operation.copyImage',
      'operation.zoomOut',
      'operation.zoomIn',
      'operation.download',
      'operation.openInNewTab',
      'operation.close',
      'lightbox.next',
    ]) {
      const control = button(name).element()
      const { left, top, width, height } = control.getBoundingClientRect()
      const stack = document.elementsFromPoint(left + width / 2, top + height / 2)
      expect(control.contains(stack[0]!)).toBe(true)
      expect(stack).toContain(image().element())
      const { backgroundColor, color } = getComputedStyle(control)
      const contrast =
        (luminanceOverWhite(backgroundColor, color) + 0.05) /
        (luminanceOverWhite(backgroundColor) + 0.05)
      expect(contrast).toBeGreaterThanOrEqual(4.5)
    }
  },
)
