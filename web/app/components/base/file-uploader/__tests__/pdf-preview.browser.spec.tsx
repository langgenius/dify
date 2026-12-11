import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createPreviewPdf,
  guardPreviewFetch,
  hasPaintedPdfText,
} from '@/test/fixtures/preview-files'
import { TransferMethod } from '@/types/app'
import { FileItem } from '../file-uploader-in-chat-input/file-item'

beforeEach(() => onTestFinished(guardPreviewFetch()))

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
    contrast: (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05),
  }
}

async function openPdf() {
  await page.viewport(1024, 768)
  await render(
    <FileItem
      file={{
        id: 'pdf-1',
        name: 'document.pdf',
        type: 'application/pdf',
        size: 2048,
        progress: 100,
        transferMethod: TransferMethod.local_file,
        supportFileType: 'document',
        originalFile: createPreviewPdf('document.pdf'),
      }}
      canPreview
    />,
  )
  await page.getByRole('button', { name: 'document.pdf' }).click()
  const dialog = page.getByRole('dialog', { name: 'document.pdf' })
  const text = dialog.getByText('Dify local preview')
  await expect.element(text).toBeVisible()
  await expect.poll(() => hasPaintedPdfText(dialog.element())).toBe(true)
  await document.fonts.ready
  // Cached PDFs can paint before the dialog's native entry-scale transition finishes.
  await expect
    .poll(() =>
      dialog
        .element()
        .getAnimations()
        .some((animation) => animation.playState === 'running'),
    )
    .toBe(false)
  return { dialog, text }
}

it('bounds the rendered PDF zoom and restores readable original sizing after reopening', async () => {
  const { dialog, text } = await openPdf()
  const initialWidth = text.element().getBoundingClientRect().width
  expect(initialWidth).toBeGreaterThan(0)
  const zoomIn = dialog.getByRole('button', { name: 'common.operation.zoomIn' })
  const zoomOut = dialog.getByRole('button', { name: 'common.operation.zoomOut' })
  const width = () => text.element().getBoundingClientRect().width
  await zoomIn.click()
  await expect.poll(width).toBeCloseTo(initialWidth * 1.2, 0)
  await zoomOut.click()
  await expect.poll(width).toBeCloseTo(initialWidth, 0)
  for (let step = 0; step < 20; step++) await zoomIn.click()
  await expect.poll(width).toBeCloseTo(initialWidth * 15, 0)
  for (let step = 0; step < 25; step++) await zoomOut.click()
  await expect.poll(width).toBeCloseTo(initialWidth * 0.5, 0)
  // These must remain hittable above the scaled document.
  await dialog.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  const trigger = page.getByRole('button', { name: 'document.pdf' })
  await expect.element(trigger).toHaveFocus()
  await trigger.click()
  await expect.element(text).toBeVisible()
  await expect.poll(width).toBeCloseTo(initialWidth, 0)
})

it('zooms the loaded PDF with popup shortcuts while Close keeps native focus', async () => {
  const { dialog, text } = await openPdf()
  const close = dialog.getByRole('button', { name: 'common.operation.close' })
  await expect.element(close).toHaveFocus()
  const initialWidth = text.element().getBoundingClientRect().width
  await userEvent.keyboard('{ArrowUp}')
  await expect
    .poll(() => text.element().getBoundingClientRect().width / initialWidth)
    .toBeCloseTo(1.2, 2)
  await expect.element(close).toHaveFocus()
  await userEvent.keyboard('{ArrowDown}')
  await expect
    .poll(() => text.element().getBoundingClientRect().width / initialWidth)
    .toBeCloseTo(1, 2)
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
})

it('keeps PDF text selectable for native browser highlighting', async () => {
  const { text } = await openPdf()
  const { height } = text.element().getBoundingClientRect()

  await text.dblClick({ position: { x: 5, y: height / 2 } })

  await expect.poll(() => window.getSelection()?.toString()).toBe('Dify')
})

it.each(['light', 'dark'] as const)(
  'keeps zoom and close controls high-contrast over an enlarged white PDF page in %s mode',
  async (theme) => {
    onTestFinished(() => {
      document.documentElement.dataset.theme = 'light'
    })
    document.documentElement.dataset.theme = theme

    const { dialog } = await openPdf()
    const zoomIn = dialog.getByRole('button', { name: 'common.operation.zoomIn' })
    for (let step = 0; step < 6; step++) await zoomIn.click()

    const pdfPage = dialog.element().querySelector('.page') as HTMLElement
    expect(pdfPage).not.toBeNull()
    await expect.poll(() => pdfPage.getBoundingClientRect().right).toBeGreaterThan(1000)
    await expect.poll(() => pdfPage.getBoundingClientRect().top).toBeLessThanOrEqual(24)

    for (const name of [
      'common.operation.zoomOut',
      'common.operation.zoomIn',
      'common.operation.close',
    ]) {
      const control = dialog.getByRole('button', { name }).element() as HTMLElement
      const rect = control.getBoundingClientRect()
      const stack = document.elementsFromPoint(
        rect.left + rect.width / 2,
        rect.top + rect.height / 2,
      )
      expect(stack[0] === control || control.contains(stack[0]!)).toBe(true)
      expect(stack.some((el) => el === pdfPage || pdfPage.contains(el))).toBe(true)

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
