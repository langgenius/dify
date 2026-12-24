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

it('opens a long screenshot at its top, wide enough to read', async () => {
  await open(svg(800, 8000))
  await expect.poll(() => rect().width).toBeCloseTo(800)
  expect(rect().top).toBeGreaterThan(0)
  await dialog().wheel({ delta: { y: 300 } })
  await expect.poll(() => rect().top).toBeLessThan(0)
})

it('keeps every control reachable over a zoomed white image', async () => {
  await open(svg(1600, 1000, 'white'), svg(1600, 1000))
  for (let count = 0; count < 3; count++) await button('operation.zoomIn').click()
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
    const hit = document.elementFromPoint(left + width / 2, top + height / 2)
    expect(control.contains(hit)).toBe(true)
  }
})
