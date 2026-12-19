import {
  Drawer,
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import ImagePreview from '../image-preview'

const imageUrl = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="teal" /></svg>')}`

function srgbToLinear(channel: number) {
  const value = channel / 255
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
}

function relativeLuminance([r, g, b]: [number, number, number]) {
  return 0.2126 * srgbToLinear(r) + 0.7152 * srgbToLinear(g) + 0.0722 * srgbToLinear(b)
}

function measureContrastOverWhite(button: HTMLElement) {
  const canvas = document.createElement('canvas')
  canvas.width = 1
  canvas.height = 1
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, 1, 1)
  ctx.fillStyle = getComputedStyle(button).backgroundColor
  ctx.fillRect(0, 0, 1, 1)
  const bgData = ctx.getImageData(0, 0, 1, 1).data
  const bg: [number, number, number] = [bgData[0]!, bgData[1]!, bgData[2]!]

  const icon = button.querySelector('span')!
  ctx.fillStyle = `rgb(${bg[0]}, ${bg[1]}, ${bg[2]})`
  ctx.fillRect(0, 0, 1, 1)
  ctx.fillStyle = getComputedStyle(icon).color
  ctx.fillRect(0, 0, 1, 1)
  const fgData = ctx.getImageData(0, 0, 1, 1).data
  const fg: [number, number, number] = [fgData[0]!, fgData[1]!, fgData[2]!]

  const l1 = relativeLuminance(fg)
  const l2 = relativeLuminance(bg)
  return {
    bg,
    fg,
    contrast: (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05),
  }
}

it('keeps the portalled preview fullscreen and owns arrows only while open', async () => {
  // Real layout and native initial focus prove the popup/content split retains the preview boundary.

  function PreviewHost() {
    const [open, setOpen] = useState(false)
    const [index, setIndex] = useState(1)
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Open preview
        </button>
        {open && (
          <ImagePreview
            url={imageUrl}
            title={`Local preview ${index}`}
            onPrev={() => setIndex((current) => current - 1)}
            onNext={() => setIndex((current) => current + 1)}
            onCancel={() => setOpen(false)}
          />
        )}
      </>
    )
  }

  await page.viewport(960, 640)
  const screen = await render(<PreviewHost />)
  await screen.getByRole('button', { name: 'Open preview' }).click()
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog).toBeVisible()
  await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true)
  const bounds = dialog.element().getBoundingClientRect()
  expect(bounds.x).toBeCloseTo(0)
  expect(bounds.y).toBeCloseTo(0)
  expect(bounds.width).toBeCloseTo(960)
  expect(bounds.height).toBeCloseTo(640)

  const image = dialog.getByRole('img')
  await expect.element(image).toBeVisible()
  await (image.element() as HTMLImageElement).decode()
  await expect.poll(() => image.element().getBoundingClientRect().width).toBeGreaterThan(0)
  const initialWidth = image.element().getBoundingClientRect().width
  await userEvent.keyboard('{ArrowRight>3/}')
  await expect.element(dialog).toHaveAccessibleName('Local preview 2')
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(dialog).toHaveAccessibleName('Local preview 3')
  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(dialog).toHaveAccessibleName('Local preview 2')
  await userEvent.keyboard('{ArrowUp>3/}')
  await expect
    .poll(() => image.element().getBoundingClientRect().width)
    .toBeCloseTo(initialWidth * 1.2 ** 3)

  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await userEvent.keyboard('{ArrowRight}{ArrowUp}')
  await screen.getByRole('button', { name: 'Open preview' }).click()
  await expect.element(dialog).toHaveAccessibleName('Local preview 2')
})

it('zooms and pans without exposing blank edges, then recenters when zoomed out', async () => {
  // Native wheel/drag events and actual image bounds catch pan math hidden by mocked rectangles.
  await page.viewport(480, 320)
  const largeImage = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800"><rect width="1200" height="800" fill="teal" /></svg>')}`
  const screen = await render(
    <ImagePreview url={largeImage} title="Pan preview" onCancel={() => {}} />,
  )
  const dialog = screen.getByRole('dialog', { name: 'Pan preview' })
  const image = dialog.getByRole('img', { name: 'Pan preview' })
  await expect.element(image).toBeVisible()
  await (image.element() as HTMLImageElement).decode()
  await expect.poll(() => image.element().getBoundingClientRect().width).toBeGreaterThan(0)
  const initial = image.element().getBoundingClientRect()
  await screen.getByRole('button', { name: 'common.operation.zoomIn' }).click()
  await expect
    .poll(() => image.element().getBoundingClientRect().width)
    .toBeCloseTo(initial.width * 1.2)
  await dialog.wheel({ direction: 'up', times: 2 })
  await expect
    .poll(() => image.element().getBoundingClientRect().width)
    .toBeCloseTo(initial.width * 1.2 ** 3)
  const zoomed = image.element().getBoundingClientRect()
  await userEvent.dragAndDrop(image, dialog, {
    sourcePosition: { x: zoomed.width / 2, y: zoomed.height / 2 },
    targetPosition: { x: 445, y: 280 },
    steps: 8,
  })
  await expect.poll(() => image.element().getBoundingClientRect().left).toBeCloseTo(32)
  await expect.poll(() => image.element().getBoundingClientRect().top).toBeCloseTo(32)
  const panned = image.element().getBoundingClientRect()
  expect(panned.left).toBeLessThanOrEqual(32)
  expect(panned.right).toBeGreaterThanOrEqual(448)
  await dialog.hover({ position: { x: 240, y: 160 } })
  await expect.poll(() => image.element().getBoundingClientRect().left).toBeCloseTo(panned.left)
  await dialog.wheel({ direction: 'down', times: 2 })
  await expect
    .poll(() => image.element().getBoundingClientRect().width)
    .toBeCloseTo(initial.width * 1.2)
  await screen.getByRole('button', { name: 'common.operation.zoomOut' }).click()
  await expect.poll(() => image.element().getBoundingClientRect().left).toBeCloseTo(initial.left)
  await expect.poll(() => image.element().getBoundingClientRect().width).toBeCloseTo(initial.width)
})

it.each(['light', 'dark'] as const)(
  'keeps action and close controls high-contrast over an enlarged white image in %s mode',
  async (theme) => {
    onTestFinished(() => {
      document.documentElement.dataset.theme = 'light'
    })
    document.documentElement.dataset.theme = theme

    await page.viewport(960, 640)
    const whiteImage = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="800"><rect width="1200" height="800" fill="#ffffff" /></svg>')}`
    const screen = await render(
      <ImagePreview url={whiteImage} title="White image" onCancel={() => {}} />,
    )

    const dialog = screen.getByRole('dialog', { name: 'White image' })
    const image = dialog.getByRole('img', { name: 'White image' })
    await expect.element(image).toBeVisible()
    await (image.element() as HTMLImageElement).decode()

    const zoomIn = dialog.getByRole('button', { name: 'common.operation.zoomIn' })
    await zoomIn.click()
    await zoomIn.click()
    await expect.poll(() => image.element().getBoundingClientRect().right).toBeGreaterThan(960)
    await expect.poll(() => image.element().getBoundingClientRect().top).toBeLessThanOrEqual(0)

    const controlNames = [
      'common.operation.copyImage',
      'common.operation.zoomOut',
      'common.operation.zoomIn',
      'common.operation.download',
      'common.operation.openInNewTab',
      'common.operation.cancel',
    ]

    for (const name of controlNames) {
      const control = dialog.getByRole('button', { name }).element() as HTMLElement
      const rect = control.getBoundingClientRect()
      const stack = document.elementsFromPoint(
        rect.left + rect.width / 2,
        rect.top + rect.height / 2,
      )
      expect(stack[0] === control || control.contains(stack[0]!)).toBe(true)
      expect(stack).toContain(image.element())

      const { bg, contrast } = measureContrastOverWhite(control)
      expect(bg[0]).toBeLessThan(100)
      expect(bg[1]).toBeLessThan(100)
      expect(bg[2]).toBeLessThan(100)
      expect(contrast).toBeGreaterThanOrEqual(4.5)
    }

    await userEvent.keyboard('{Tab}')
    const focused = document.activeElement as HTMLElement | null
    expect(focused?.tagName).toBe('BUTTON')
    expect(focused?.matches(':focus-visible')).toBe(true)
    expect(getComputedStyle(focused!).outlineStyle).toBe('solid')
    expect(getComputedStyle(focused!).outlineWidth).toBe('2px')
  },
)

it('paints the scrim on its backdrop across the viewport when opened inside a drawer', async () => {
  await render(
    <Drawer defaultOpen swipeDirection="right">
      <DrawerPortal>
        <DrawerBackdrop className="bg-transparent" />
        <DrawerViewport>
          <DrawerPopup aria-label="Conversation details">
            <ImagePreview url={imageUrl} title="Local preview" onCancel={() => {}} />
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>,
  )
  const dialog = page.getByRole('dialog', { name: 'Local preview' })
  await expect.element(dialog).toBeVisible()
  const painted = document
    .elementsFromPoint(1, 1)
    .find((element) => getComputedStyle(element).backgroundColor !== 'rgba(0, 0, 0, 0)')
  expect(painted?.parentElement).toBe(dialog.element().parentElement)
  expect(painted).not.toBe(dialog.element())
  expect(painted?.getAttribute('role')).toBe('presentation')
  expect(getComputedStyle(painted!).backgroundColor).toBe('oklab(0 0 0 / 0.8)')
})
