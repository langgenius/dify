import type { AgentFaceEntry, AgentFaceIcon, AgentFaceId } from './faces'
import type { FaceBackgroundToken, FacePaletteAccent, FaceSurfaceId } from './palette'
import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaces, parseAgentFaceId } from './faces'
import {
  DEFAULT_FACE_SURFACE,
  FACE_PALETTES,
  FACE_SURFACES,
  formatFaceBackground,
  parseFaceBackground,
  resolveFaceStyle,
} from './palette'

/** One face for each of 20 eye and antenna pairs, in gallery order. */
const CURATED_FACE_INDEXES = [
  0, 1, 30, 26, 64, 61, 60, 70, 241, 255, 253, 240, 139, 121, 120, 129, 229, 180, 181, 205,
]

export function getCuratedAgentFaces(): AgentFaceEntry[] {
  const faces = getAgentFaces()
  return CURATED_FACE_INDEXES.map((index) => faces[index]!)
}

export type FaceIconDraft = {
  readonly icon: AgentFaceIcon
  readonly background: FaceBackgroundToken
}

/**
 * Resolves the initial face draft for a picker session from an optional committed icon,
 * or picks an unused anti-collision face when opening from a non-face icon.
 */
export function createInitialFaceDraft({
  icon,
  background,
  usedFaceIds,
}: {
  icon?: string | null
  background?: string | null
  usedFaceIds?: readonly AgentFaceId[]
}): FaceIconDraft {
  const existingFace = getAgentFaceByIcon(icon)
  if (existingFace) {
    const { palette, surface } = resolveFaceStyle(existingFace.defaultPalette, background)
    return {
      icon: formatAgentFaceIcon(existingFace.id),
      background: formatFaceBackground(palette.accent, surface.id),
    }
  }
  const picked = pickAntiCollisionAgentFace({ usedFaceIds })
  return {
    icon: picked.icon,
    background: picked.background,
  }
}

const pickRandom = <T>(items: readonly T[]) => items[Math.floor(Math.random() * items.length)]!

/**
 * Picks a random face for new agents and "Try your luck". Prefers unused faces whose eyes differ from
 * the current face, and never repeats the current face, avoided colors, or avoided gray surfaces.
 */
export function pickAntiCollisionAgentFace({
  usedFaceIds = [],
  avoidAccents = [],
  avoidSurfaceIds = [],
  current,
}: {
  usedFaceIds?: readonly AgentFaceId[]
  /** At most a few of the palette colors. */
  avoidAccents?: readonly FacePaletteAccent[]
  /** At most a few of the gray paper surfaces. */
  avoidSurfaceIds?: readonly FaceSurfaceId[]
  current?: AgentFaceEntry
} = {}): {
  face: AgentFaceEntry
  icon: ReturnType<typeof formatAgentFaceIcon>
  accent: FacePaletteAccent
  surfaceId: FaceSurfaceId
  background: FaceBackgroundToken
} {
  const others = getAgentFaces().filter((face) => face !== current)
  const unused = others.filter((face) => !usedFaceIds.includes(face.id))
  const different = unused.filter((face) => face.attrs.eyes !== current?.attrs.eyes)
  const face = pickRandom([different, unused, others].find((pool) => pool.length)!)
  const palettePool = FACE_PALETTES.filter(({ accent }) => !avoidAccents.includes(accent))
  const palette = pickRandom(palettePool.length ? palettePool : FACE_PALETTES)
  const surfacePool = FACE_SURFACES.filter(({ id }) => !avoidSurfaceIds.includes(id))
  const surface =
    pickRandom(surfacePool.length ? surfacePool : FACE_SURFACES) ?? DEFAULT_FACE_SURFACE
  return {
    face,
    icon: formatAgentFaceIcon(face.id),
    accent: palette.accent,
    surfaceId: surface.id,
    background: formatFaceBackground(palette.accent, surface.id),
  }
}

export function extractUsedAgentFaceIds(
  icons: Iterable<{ icon?: string | null; icon_background?: string | null }>,
): { usedFaceIds: AgentFaceId[]; avoidAccents: FacePaletteAccent[] } {
  const usedFaceIds: AgentFaceId[] = []
  const avoidAccents: FacePaletteAccent[] = []
  for (const item of icons) {
    const faceId = parseAgentFaceId(item.icon)
    if (faceId) {
      usedFaceIds.push(faceId)
      if (avoidAccents.length < 3) {
        const matchedPalette = parseFaceBackground(item.icon_background).palette
        if (matchedPalette) avoidAccents.push(matchedPalette.accent)
      }
    }
  }
  return { usedFaceIds, avoidAccents }
}
