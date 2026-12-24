import { noop } from 'es-toolkit/function'
import mime from 'mime'
import { downloadBlob } from '@/utils/download'

const SVG_COPY_SIZE = 1600

function readAsDataUrl(blob: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.addEventListener('loadend', () => {
      if (typeof reader.result === 'string') resolve(reader.result)
      else reject(new Error('Unable to read image'))
    })
    reader.readAsDataURL(blob)
  })
}

async function fetchImage(src: string) {
  // oxlint-disable-next-line no-restricted-globals -- Read arbitrary image URL or data URI bytes into a Blob for the clipboard or a download.
  const response = await fetch(src)
  if (!response.ok) throw new Error('Unable to load image')
  return response.blob()
}

async function fetchImageAsPng(src: string) {
  const blob = await fetchImage(src)
  if (blob.type === 'image/png') return blob

  // Not `createImageBitmap`, which cannot decode SVG, nor an object URL, which taints the canvas for
  // an SVG with HTML in it, such as an exported workflow.
  const image = new Image()
  image.src = await readAsDataUrl(blob)
  await image.decode()
  const { naturalWidth, naturalHeight } = image
  // An SVG stays sharp at any size, and one without dimensions reports only a small default.
  const scale =
    blob.type === 'image/svg+xml'
      ? Math.max(1, SVG_COPY_SIZE / Math.max(naturalWidth, naturalHeight))
      : 1
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(naturalWidth * scale)
  canvas.height = Math.round(naturalHeight * scale)
  const context = canvas.getContext('2d')
  if (!context) throw new Error('Unable to convert image')
  context.drawImage(image, 0, 0, canvas.width, canvas.height)
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((png) => {
      if (png) resolve(png)
      else reject(new Error('Unable to encode image'))
    }, 'image/png')
  })
}

export async function copyImage(src: string) {
  if (!navigator.clipboard?.write || typeof ClipboardItem === 'undefined')
    throw new Error('Image clipboard is unavailable')

  const png = fetchImageAsPng(src)
  // Handle a rejected fetch even if clipboard permission is denied before
  // the browser consumes the item. Keep write in the click gesture for Safari.
  void png.catch(noop)
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
}

export async function downloadImage(src: string, name: string | undefined) {
  const data = await fetchImage(src)
  const extension = mime.getExtension(data.type)
  downloadBlob({ data, fileName: name?.trim() || (extension ? `image.${extension}` : 'image') })
}

export function openImageInNewTab(src: string, alt: string) {
  if (!URL.canParse(src, window.location.href)) return
  const { protocol } = new URL(src, window.location.href)
  if (protocol === 'http:' || protocol === 'https:') {
    window.open(src, '_blank', 'noopener')
    return
  }
  if (protocol !== 'data:' && protocol !== 'blob:') return
  // Browsers block navigation to data URLs, and an SVG blob would run its scripts on this origin.
  const tab = window.open()
  if (!tab) return
  const image = tab.document.createElement('img')
  image.src = src
  image.alt = alt
  tab.document.body.appendChild(image)
}
