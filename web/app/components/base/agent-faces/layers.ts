import type { AgentFaceEntry } from './faces'
import { FACE_INK, resolveFaceStyle } from './palette'

export type AgentFaceDetail = 'full' | 'compact' | 'tiny'

type AgentFaceLayer = { readonly d: string; readonly fill: string }

/** The painted shapes of a face, bottom to top. Every renderer draws these on its own paper. */
export function getAgentFaceLayers(
  face: AgentFaceEntry,
  background: string | null | undefined,
  detail: AgentFaceDetail,
): AgentFaceLayer[] {
  const { palette } = resolveFaceStyle(face.defaultPalette, background)
  const { geometry } = face
  return [
    { d: detail === 'tiny' ? '' : geometry.bodyPath, fill: palette.layer },
    { d: detail === 'full' ? geometry.dotsPath : '', fill: FACE_INK },
    { d: geometry.headPath, fill: FACE_INK },
    { d: geometry.accentPath, fill: palette.accent },
  ].filter(({ d }) => d)
}

/** A standalone SVG document, for places that take an image URL instead of React elements. */
export function renderAgentFaceSvg(face: AgentFaceEntry, background?: string | null) {
  const { surface } = resolveFaceStyle(face.defaultPalette, background)
  const [x, y, width, height] = face.geometry.tinyViewBox.split(' ')
  const layers = getAgentFaceLayers(face, background, 'tiny')
    .map(({ d, fill }) => `<path d="${d}" fill="${fill}"/>`)
    .join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${face.geometry.tinyViewBox}"><rect x="${x}" y="${y}" width="${width}" height="${height}" rx="4" fill="${surface.light}"/>${layers}</svg>`
}
