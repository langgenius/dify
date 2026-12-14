import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import ShareQRCode from '..'

const downloads = vi.hoisted(() => ({
  save: vi.fn<(value: { url: string; fileName: string }) => void>(),
}))
// boundary: capture the file-save request; Chromium still encodes and decodes the actual QR PNG.
vi.mock('@/utils/download', () => ({ downloadUrl: downloads.save }))

async function openQrPopup(trigger: string) {
  const button = page.getByRole('button', { name: trigger, exact: true })
  button.element().focus()
  await userEvent.keyboard('{Enter}')
  const popup = page.getByRole('dialog', { name: trigger })
  await expect.element(popup).toBeVisible()
  return popup
}

async function decodeQrPng(url: string) {
  // Decode the real export: a fake toDataURL string cannot prove the PNG is usable.
  const image = new Image()
  image.src = url
  await image.decode()
  const canvas = document.createElement('canvas')
  canvas.width = image.naturalWidth
  canvas.height = image.naturalHeight
  const context = canvas.getContext('2d')!
  context.drawImage(image, 0, 0)
  const pixel = (x: number, y: number) => Array.from(context.getImageData(x, y, 1, 1).data)
  return {
    width: image.naturalWidth,
    height: image.naturalHeight,
    // The finder pattern has a black border, white ring, and black center.
    finderPixels: [pixel(3, 3), pixel(10, 10), pixel(20, 20)],
  }
}

it('exports the rendered QR image with default labels', async () => {
  await render(<ShareQRCode content="https://example.com" />)
  const popup = await openQrPopup('appOverview.overview.appInfo.qrcode.title')
  await popup
    .getByRole('button', { name: 'appOverview.overview.appInfo.qrcode.download', exact: true })
    .click()
  expect(downloads.save).toHaveBeenCalledOnce()
  const saved = downloads.save.mock.calls[0]![0]
  expect(saved.fileName).toBe('qrcode.png')
  expect(await decodeQrPng(saved.url)).toEqual({
    width: 160,
    height: 160,
    finderPixels: [
      [0, 0, 0, 255],
      [255, 255, 255, 255],
      [0, 0, 0, 255],
    ],
  })
})

it('exports the rendered QR image with custom caller labels', async () => {
  await render(
    <ShareQRCode
      content="https://example.com"
      triggerLabel="Show QR code"
      scanLabel="Scan to share"
      downloadLabel="Download QR code"
    />,
  )
  const popup = await openQrPopup('Show QR code')
  await expect.element(popup.getByText('Scan to share')).toBeVisible()
  await popup.getByRole('button', { name: 'Download QR code', exact: true }).click()
  expect(downloads.save).toHaveBeenCalledOnce()
  const saved = downloads.save.mock.calls[0]![0]
  expect(saved.fileName).toBe('qrcode.png')
  expect(await decodeQrPng(saved.url)).toEqual({
    width: 160,
    height: 160,
    finderPixels: [
      [0, 0, 0, 255],
      [255, 255, 255, 255],
      [0, 0, 0, 255],
    ],
  })
})
