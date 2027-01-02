import type { MockInstance } from 'vite-plus/test'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { apiError, hold, networkError, route, setupFakeApi } from '@/test/fake-api'
import { createImageFile, readImagePixels } from '@/test/fixtures/image-files'
import fixtureUrl from '@/test/fixtures/media/preview.svg?url&no-inline'
import { Lightbox, LightboxContent, LightboxTrigger } from '..'

let png: File
let dataImage: string
let copied: Blob | undefined
let clipboardWrite: MockInstance<Clipboard['write']>
const button = (action: string) => page.getByRole('button', { name: `common.operation.${action}` })
const fullUrl = () => new URL(fixtureUrl, window.location.href).href
const imagePath = () => new URL(fixtureUrl, window.location.href).pathname

// Served images are fetched from the page origin; data/blob decoding stays native.
const fake = setupFakeApi(() => ({
  routes: [route('GET', 'origin', imagePath(), () => new Response(png))],
}))
const servedImage = () => fake.route('GET', 'origin', imagePath())

beforeAll(async () => {
  png = await createImageFile()
  dataImage = await new Promise<string>((resolve) => {
    const reader = new FileReader()
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
    reader.readAsDataURL(png)
  })
})

beforeEach(() => {
  copied = undefined
  // boundary: the system clipboard is shared by spec files running in parallel; ClipboardItem, decoding and conversion stay real.
  clipboardWrite = vi.spyOn(navigator.clipboard, 'write').mockImplementation(async (items) => {
    copied = await items[0]!.getType('image/png')
  })
})
afterEach(() => {
  toast.dismiss()
  vi.restoreAllMocks()
})

async function setup({ src = dataImage, name = 'Preview Image' } = {}) {
  await render(
    <>
      <Lightbox items={[{ value: 'image', src, name }]}>
        <LightboxTrigger value="image">Open preview</LightboxTrigger>
        <LightboxContent />
      </Lightbox>
      <AppToaster timeout={0} />
    </>,
  )
  await page.getByRole('button', { name: 'Open preview' }).click()
}

it.each(['absolute', 'relative'])(
  'opens a served image with an %s URL in a new tab',
  async (kind) => {
    await page.viewport(640, 480)
    const url = kind === 'absolute' ? fullUrl() : fixtureUrl
    // boundary: popup navigation is a browser-owned external effect.
    const windowOpen = vi.spyOn(window, 'open').mockReturnValue(null)
    await setup({ src: url })
    await button('openInNewTab').click()
    expect(windowOpen).toHaveBeenCalledExactlyOnceWith(url, '_blank', 'noopener')
    await expect.element(page.getByRole('dialog', { name: 'Preview Image' })).toBeVisible()
  },
)

it('opens an inline image in a new tab with its name treated as text', async () => {
  await page.viewport(640, 480)
  await render(<iframe title="Image tab" sandbox="allow-same-origin" />)
  const frame = page.getByTitle('Image tab')
  await expect.element(frame).toBeInTheDocument()
  const popup = (frame.element() as HTMLIFrameElement).contentWindow!
  // boundary: route the popup into a real same-origin iframe browsing context for inspection.
  const windowOpen = vi.spyOn(window, 'open').mockReturnValue(popup)
  const name = '"><script>window.injected = true</script>'
  await setup({ name })
  await button('openInNewTab').click()
  expect(windowOpen).toHaveBeenCalledOnce()
  // This is the public document emitted to the new browsing context.
  const image = popup.document.querySelector('img')!
  await image.decode()
  expect(image.src).toBe(dataImage)
  expect(image.alt).toBe(name)
  expect(popup.document.querySelector('script')).toBeNull()
})

it.each(['permission', 'fetch'] as const)(
  'keeps the preview open after a clipboard %s failure',
  async (failure) => {
    await page.viewport(640, 480)
    // boundary: expected browser clipboard failures log outside the rendered error contract.
    vi.spyOn(console, 'error').mockImplementation(() => {})
    if (failure === 'permission')
      clipboardWrite.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'))
    else servedImage().mockRejectedValueOnce(networkError())
    await setup(failure === 'fetch' ? { src: fullUrl() } : {})
    await button('copyImage').click()
    await expect.element(page.getByText('common.operation.imageCopyFailed')).toBeVisible()
    await expect.element(page.getByRole('dialog', { name: 'Preview Image' })).toBeVisible()
    expect(copied).toBeUndefined()
  },
)

it('starts clipboard writing during the native click before the PNG request settles', async () => {
  await page.viewport(640, 480)
  const request = hold(servedImage())
  let activeGesture = false
  clipboardWrite.mockImplementationOnce(async (items) => {
    activeGesture = navigator.userActivation.isActive
    copied = await items[0]!.getType('image/png')
  })
  await setup({ src: fullUrl() })
  await button('copyImage').click()
  expect(clipboardWrite).toHaveBeenCalledOnce()
  expect(activeGesture).toBe(true)
  await request.arrived
  expect(copied).toBeUndefined()
  await expect.element(button('copyImage')).toBeVisible()
  request.resolve(new Response(png))
  await expect.element(button('imageCopied')).toBeVisible()
  expect(await readImagePixels(copied!)).toEqual({
    width: 120,
    height: 80,
    left: [255, 0, 0, 255],
    right: [0, 0, 255, 255],
  })
})

it('converts real JPEG pixels into a decodable PNG for the clipboard', async () => {
  await page.viewport(640, 480)
  const jpeg = await createImageFile({ name: 'photo.jpg', type: 'image/jpeg' })
  servedImage().mockResolvedValueOnce(new Response(jpeg))
  await setup({ src: fullUrl() })
  await button('copyImage').click()
  await expect.element(button('imageCopied')).toBeVisible()
  expect(copied!.type).toBe('image/png')
  const pixels = await readImagePixels(copied!)
  expect([pixels.width, pixels.height]).toEqual([120, 80])
  expect(pixels.left[0]).toBeGreaterThan(240)
  expect(pixels.left[2]).toBeLessThan(10)
  expect(pixels.right[2]).toBeGreaterThan(240)
  expect(pixels.right[0]).toBeLessThan(10)
})

it('copies the actual inline PNG bytes', async () => {
  await page.viewport(640, 480)
  await setup()
  await button('copyImage').click()
  await expect.element(button('imageCopied')).toBeVisible()
  expect(new Uint8Array(await copied!.arrayBuffer())).toEqual(
    new Uint8Array(await png.arrayBuffer()),
  )
})

it.each(['absolute', 'relative', 'inline'])(
  'downloads the %s image bytes with their filename',
  async (source) => {
    await page.viewport(640, 480)
    const name = source === 'relative' ? '' : 'Screenshot.png'
    const src = source === 'inline' ? dataImage : source === 'absolute' ? fullUrl() : fixtureUrl
    // boundary: object URL allocation and release are browser-owned download resource effects.
    const createObjectURL = vi.spyOn(URL, 'createObjectURL')
    const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL')
    const downloads: { href: string; name: string; target: string }[] = []
    // boundary: the browser download handoff is observable only through the activated anchor.
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloads.push({ href: this.href, name: this.download, target: this.target })
    })
    await setup({ src, name })
    await button('download').click()
    await expect.poll(() => downloads.length).toBe(1)
    expect(downloads[0]).toEqual({
      href: expect.stringMatching(/^blob:/),
      name: name || 'image.png',
      target: '',
    })
    const blob = createObjectURL.mock.calls[0]![0] as Blob
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(
      new Uint8Array(await png.arrayBuffer()),
    )
    expect(revokeObjectURL).toHaveBeenCalledWith(downloads[0]!.href)
    await expect
      .element(page.getByRole('dialog', { name: name || 'common.lightbox.title' }))
      .toBeVisible()
  },
)

it.each(['network', 'http'])(
  'keeps the preview open after a %s download failure',
  async (failure) => {
    await page.viewport(640, 480)
    if (failure === 'network') servedImage().mockRejectedValueOnce(networkError())
    else servedImage().mockRejectedValueOnce(apiError({ status: 403, message: 'Forbidden' }))
    // boundary: the browser download handoff must not activate after transport failure.
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    await setup({ src: fullUrl() })
    await button('download').click()
    await expect.element(page.getByText('common.operation.downloadFailed')).toBeVisible()
    await expect.element(page.getByRole('dialog', { name: 'Preview Image' })).toBeVisible()
    expect(download).not.toHaveBeenCalled()
  },
)

it.each([
  [
    'without dimensions',
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 80"><rect width="60" height="80" fill="#f00"/><rect x="60" width="60" height="80" fill="#00f"/></svg>',
  ],
  [
    'with HTML in it, like an exported workflow',
    '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80"><foreignObject width="120" height="80"><div xmlns="http://www.w3.org/1999/xhtml" style="height:80px;background:linear-gradient(90deg,#f00 50%,#00f 50%)"></div></foreignObject></svg>',
  ],
])('copies an SVG %s as sharp PNG pixels', async (_, markup) => {
  await page.viewport(640, 480)
  await setup({ src: `data:image/svg+xml,${encodeURIComponent(markup)}` })
  await button('copyImage').click()
  await expect.element(button('imageCopied')).toBeVisible()
  expect(await readImagePixels(copied!)).toEqual({
    width: 1600,
    height: 1067,
    left: [255, 0, 0, 255],
    right: [0, 0, 255, 255],
  })
})
