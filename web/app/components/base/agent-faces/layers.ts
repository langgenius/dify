import type { AgentFaceEntry } from './faces'
import { FACE_INK, resolveFacePalette } from './palette'

export type AgentFaceDetail = 'full' | 'compact' | 'tiny'

type AgentFaceLayer = { readonly d: string; readonly fill: string }

/** The painted shapes of a face, bottom to top. Every renderer draws these on its own paper. */
export function getAgentFaceLayers(
  face: AgentFaceEntry,
  accent: string | null | undefined,
  detail: AgentFaceDetail,
): AgentFaceLayer[] {
  const palette = resolveFacePalette(face.defaultPaletteIndex, accent)
  const { geometry } = face
  const dots = geometry.accentDots.map(
    ([cx, cy]) => `M${cx - 1} ${cy}a1 1 0 1 0 2 0a1 1 0 1 0-2 0z`,
  )
  return [
    { d: detail === 'tiny' ? '' : geometry.bodyPath, fill: palette.layer },
    { d: detail === 'full' ? geometry.dotsPath : '', fill: FACE_INK },
    { d: geometry.headPath, fill: FACE_INK },
    { d: geometry.accentRectsPath + dots.join(''), fill: palette.accent },
  ].filter(({ d }) => d)
}

/** A standalone SVG document, for places that take an image URL instead of React elements. */
export function renderAgentFaceSvg(face: AgentFaceEntry, accent?: string | null) {
  const [x, y, width, height] = face.geometry.tinyViewBox.split(' ')
  const layers = getAgentFaceLayers(face, accent, 'tiny')
    .map(({ d, fill }) => `<path d="${d}" fill="${fill}"/>`)
    .join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${face.geometry.tinyViewBox}"><rect x="${x}" y="${y}" width="${width}" height="${height}" rx="4" fill="#F4F1EA"/>${layers}</svg>`
}
