import type { AgentFaceEntry } from './faces'
import type { FacePalettePair, FaceSurface } from './palette'
import { FACE_INK, resolveFaceStyle } from './palette'

export type AgentFaceDetail = 'full' | 'compact' | 'tiny'

type AgentFaceLayer = { readonly d: string; readonly fill: string }

type AgentFaceStyleInput = {
  palette?: FacePalettePair
  background?: string | null
}

function buildAgentFaceLayers(
  face: AgentFaceEntry,
  palette: FacePalettePair,
  detail: AgentFaceDetail,
): AgentFaceLayer[] {
  const { geometry } = face
  return [
    { d: detail === 'tiny' ? '' : geometry.bodyPath, fill: palette.layer },
    { d: detail === 'full' ? geometry.dotsPath : '', fill: FACE_INK },
    { d: geometry.headPath, fill: FACE_INK },
    { d: geometry.accentPath, fill: palette.accent },
  ].filter(({ d }) => d)
}

/** Resolves the paper surface and bottom-to-top vector layers for a face in one pass. */
export function resolveAgentFaceRender(
  face: AgentFaceEntry,
  detail: AgentFaceDetail,
  style?: AgentFaceStyleInput,
): { surface: FaceSurface; layers: AgentFaceLayer[] } {
  const { palette, surface } = resolveFaceStyle(
    face.defaultPalette,
    style?.palette,
    style?.background,
  )
  return {
    surface,
    layers: buildAgentFaceLayers(face, palette, detail),
  }
}

/** A standalone SVG document, for places that take an image URL instead of React elements. */
export function renderAgentFaceSvg(face: AgentFaceEntry, style?: AgentFaceStyleInput) {
  const { surface, layers } = resolveAgentFaceRender(face, 'tiny', style)
  const [x, y, width, height] = face.geometry.tinyViewBox.split(' ')
  const paths = layers.map(({ d, fill }) => `<path d="${d}" fill="${fill}"/>`).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${face.geometry.tinyViewBox}"><rect x="${x}" y="${y}" width="${width}" height="${height}" rx="4" fill="${surface.light}"/>${paths}</svg>`
}
