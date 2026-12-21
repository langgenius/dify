/**
 * Canvas renderer and PNG export helpers for Agent Faces v5.2 avatars.
 *
 * Uses integer multiples of the 20×20 cell grid (160px preview, 320px upload)
 * so body checker dots and 2×2 circular accents render without subpixel blur.
 */

import type { AutoAvatarResult } from './spec'
import { CELL_GRID_COUNT, CELL_GRID_SIZE, findAccentDotOrigins } from './spec'

const AUTO_AVATAR_PREVIEW_SIZE = 160
const AUTO_AVATAR_EXPORT_SIZE = 320

type RenderableAvatar = Pick<AutoAvatarResult, 'grid' | 'bg' | 'ink' | 'layer' | 'accent'>

type RenderAutoAvatarOptions = {
  dots?: boolean
}

function renderAutoAvatar(
  ctx: CanvasRenderingContext2D,
  avatar: RenderableAvatar,
  sizePx: number,
  { dots = sizePx >= 80 }: RenderAutoAvatarOptions = {},
): void {
  const g = avatar.grid
  const u = sizePx / CELL_GRID_SIZE
  ctx.fillStyle = avatar.bg
  ctx.fillRect(0, 0, sizePx, sizePx)

  let by0 = CELL_GRID_SIZE
  let bx0 = CELL_GRID_SIZE
  for (let i = 0; i < CELL_GRID_COUNT; i++) {
    if (g[i] === 2) {
      by0 = Math.min(by0, Math.floor(i / CELL_GRID_SIZE))
      bx0 = Math.min(bx0, i % CELL_GRID_SIZE)
    }
  }

  const dotAt = findAccentDotOrigins(g)

  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    for (let x = 0; x < CELL_GRID_SIZE; x++) {
      const i = y * CELL_GRID_SIZE + x
      const v = g[i]
      if (!v) continue

      const x0 = Math.round(x * u)
      const y0 = Math.round(y * u)
      const w = Math.round((x + 1) * u) - x0
      const h = Math.round((y + 1) * u) - y0

      if (v === 1) {
        ctx.fillStyle = avatar.ink
        ctx.fillRect(x0, y0, w, h)
      } else if (v === 2) {
        ctx.fillStyle = avatar.layer
        ctx.fillRect(x0, y0, w, h)
        if (dots && (y - by0 + x - bx0) % 2 === 0) {
          ctx.fillStyle = avatar.ink
          ctx.fillRect(x * u + 0.25 * u, y * u + 0.25 * u, 0.5 * u, 0.5 * u)
        }
      } else if (dotAt.has(i)) {
        const [ty, tx] = dotAt.get(i)!
        if (ty === y && tx === x) {
          ctx.fillStyle = avatar.accent
          ctx.beginPath()
          ctx.arc((x + 1) * u, (y + 1) * u, u, 0, Math.PI * 2)
          ctx.fill()
        }
      } else {
        ctx.fillStyle = avatar.accent
        ctx.fillRect(x0, y0, w, h)
      }
    }
  }
}

function createRenderedCanvas(avatar: RenderableAvatar, sizePx: number): HTMLCanvasElement | null {
  if (typeof document === 'undefined') return null
  const canvas = document.createElement('canvas')
  canvas.width = sizePx
  canvas.height = sizePx
  let ctx: CanvasRenderingContext2D | null = null
  try {
    ctx = canvas.getContext('2d')
  } catch {
    return null
  }
  if (!ctx) return null
  renderAutoAvatar(ctx, avatar, sizePx)
  return canvas
}

/** Render an avatar to a PNG data URL for instant preview, or `null` if 2D canvas is unavailable. */
export function renderAutoAvatarDataUrl(
  avatar: RenderableAvatar,
  sizePx = AUTO_AVATAR_PREVIEW_SIZE,
): string | null {
  const canvas = createRenderedCanvas(avatar, sizePx)
  if (!canvas) return null
  try {
    const dataUrl = canvas.toDataURL('image/png')
    return dataUrl.startsWith('data:image/') ? dataUrl : null
  } catch {
    return null
  }
}

/** Render an avatar to a PNG `File` ready for `/console/api/files/upload`, or `null` if canvas export fails. */
export async function renderAutoAvatarPngFile(
  avatar: RenderableAvatar,
  fileName = 'agent-avatar.png',
  sizePx = AUTO_AVATAR_EXPORT_SIZE,
): Promise<File | null> {
  // Encode synchronously via toDataURL instead of HTMLCanvasElement.toBlob /
  // OffscreenCanvas.convertToBlob, whose Blink CanvasAsyncBlobCreator idle task
  // can stall ~1s when the main thread is busy.
  const dataUrl = renderAutoAvatarDataUrl(avatar, sizePx)
  if (!dataUrl) return null
  const comma = dataUrl.indexOf(',')
  if (comma === -1) return null
  const binary = atob(dataUrl.slice(comma + 1))
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  return new File([bytes], fileName, { type: 'image/png' })
}
