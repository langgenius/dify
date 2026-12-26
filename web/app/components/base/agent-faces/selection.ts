import type { AgentFaceEntry, AgentFaceIcon, AgentFaceId, FaceEyes, FaceTop } from './faces'
import type { FacePaletteAccent, FacePalettePair } from './palette'
import { formatAgentFaceIcon, getAgentFaces, parseAgentFaceId } from './faces'
import { FACE_PALETTES, resolveFacePaletteByAccent } from './palette'

let cachedCuratedFaces: readonly AgentFaceEntry[] | null = null

/**
 * 20 maximally diverse faces curated deterministically from the 300-face model library,
 * spanning all 5 eye families × 5 antenna types for the 4-column picker gallery.
 * Computed lazily on first access so non-Agent IconPickers do zero decode work.
 */
export function getCuratedAgentFaces(): readonly AgentFaceEntry[] {
  if (cachedCuratedFaces) return cachedCuratedFaces
  const allFaces = getAgentFaces()
  const eyesOrder: readonly FaceEyes[] = ['cyclops', 'bar', 'dots', 'tall', 'big']
  const topOrder: readonly FaceTop[] = ['i', 'hook', 'twin', 'dot', 'none']
  const picked: AgentFaceEntry[] = []
  const used = new Set<AgentFaceId>()

  for (let eIdx = 0; eIdx < eyesOrder.length; eIdx++) {
    const eyes = eyesOrder[eIdx]
    if (!eyes) continue
    for (let t = 0; t < 4; t++) {
      const top = topOrder[(t + eIdx) % topOrder.length]
      const match = allFaces.find(
        (face) => face.attrs.eyes === eyes && face.attrs.top === top && !used.has(face.id),
      )
      if (match) {
        used.add(match.id)
        picked.push(match)
      }
    }
  }
  cachedCuratedFaces = picked
  return picked
}

export type PickedAgentFace = {
  readonly icon: AgentFaceIcon
  readonly background: FacePaletteAccent
  readonly face: AgentFaceEntry
  readonly palette: FacePalettePair
}

/**
 * Anti-collision picker across the 300-face library for default new-agent faces and "Try your luck".
 * Prefers unused faces, and avoids repeating the current face, eye family, or accent color back-to-back.
 * Has zero dependency on the text classifier so non-editor consumers stay <6 KB gzipped.
 */
export function pickAntiCollisionAgentFace(
  options: {
    usedFaceIds?: readonly AgentFaceId[]
    recentAccents?: readonly FacePaletteAccent[]
    currentId?: AgentFaceId
    currentEyes?: FaceEyes
    currentAccent?: string
    random?: () => number
  } = {},
): PickedAgentFace {
  const {
    usedFaceIds = [],
    recentAccents = [],
    currentId,
    currentEyes,
    currentAccent,
    random = Math.random,
  } = options

  const allFaces = getAgentFaces()
  let pool = allFaces.filter(
    (face) =>
      face.id !== currentId &&
      !usedFaceIds.includes(face.id) &&
      (!currentEyes || face.attrs.eyes !== currentEyes),
  )
  if (!pool.length) {
    pool = allFaces.filter((face) => face.id !== currentId && !usedFaceIds.includes(face.id))
  }
  if (!pool.length) {
    pool = allFaces.filter((face) => face.id !== currentId)
  }
  const face = pool[Math.floor(random() * pool.length)] ?? allFaces[0]!

  const recentSet = new Set(recentAccents.map((accent) => accent.toUpperCase()))
  const normalizedCurrentAccent = currentAccent?.toUpperCase()
  let palettePool = FACE_PALETTES.filter(
    (pair) =>
      (!normalizedCurrentAccent || pair.accent.toUpperCase() !== normalizedCurrentAccent) &&
      !recentSet.has(pair.accent.toUpperCase()),
  )
  if (!palettePool.length) {
    palettePool = FACE_PALETTES.filter(
      (pair) => !normalizedCurrentAccent || pair.accent.toUpperCase() !== normalizedCurrentAccent,
    )
  }
  const palette = palettePool[Math.floor(random() * palettePool.length)] ?? FACE_PALETTES[0]

  return {
    icon: formatAgentFaceIcon(face.id),
    background: palette.accent,
    face,
    palette,
  }
}

export function extractUsedAgentFaceIds(
  icons: Iterable<{ icon?: string | null; icon_background?: string | null }>,
): { usedFaceIds: AgentFaceId[]; recentAccents: FacePaletteAccent[] } {
  const usedFaceIds: AgentFaceId[] = []
  const recentAccents: FacePaletteAccent[] = []
  for (const item of icons) {
    const faceId = parseAgentFaceId(item.icon)
    if (faceId) {
      usedFaceIds.push(faceId)
      if (recentAccents.length < 3) {
        const matchedPalette = resolveFacePaletteByAccent(item.icon_background)
        if (matchedPalette) recentAccents.push(matchedPalette.accent)
      }
    }
  }
  return { usedFaceIds, recentAccents }
}
