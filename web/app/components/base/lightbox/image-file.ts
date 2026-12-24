import { noop } from 'es-toolkit/function'
import { downloadBlob } from '@/utils/download'

const extensions: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/gif': 'gif',
  'image/webp': 'webp',
  'image/avif': 'avif',
  'image/svg+xml': 'svg',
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

  const bitmap = await createImageBitmap(blob)
  try {
    const canvas = document.createElement('canvas')
    canvas.width = bitmap.width
    canvas.height = bitmap.height
    const context = canvas.getContext('2d')
    if (!context) throw new Error('Unable to convert image')
    context.drawImage(bitmap, 0, 0)
    return await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob((png) => {
        if (png) resolve(png)
        else reject(new Error('Unable to encode image'))
      }, 'image/png')
    })
  } finally {
    bitmap.close()
  }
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
  const extension = extensions[data.type]
  downloadBlob({ data, fileName: name?.trim() || (extension ? `image.${extension}` : 'image') })
}

export function openImageInNewTab(src: string, alt: string) {
  const { protocol } = new URL(src, window.location.href)
  if (['http:', 'https:', 'blob:'].includes(protocol)) {
    window.open(src, '_blank', 'noopener')
    return
  }
  // Browsers block top-level navigation to data URLs.
  if (protocol !== 'data:') return
  const tab = window.open()
  if (!tab) return
  const image = tab.document.createElement('img')
  image.src = src
  image.alt = alt
  tab.document.body.appendChild(image)
}
