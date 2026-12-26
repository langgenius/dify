import type { AgentFaceEntry, FaceEyes, FaceTop } from './faces'
import type { FacePalettePair } from './palette'
import { AGENT_FACES, formatAgentFaceIcon, parseAgentFaceId } from './faces'
import { FACE_PALETTES } from './palette'

/**
 * 20 maximally diverse faces curated deterministically from the 300-face model library,
 * spanning all 5 eye families × 5 antenna types for the 4-column picker gallery.
 */
export const CURATED_AGENT_FACES: readonly AgentFaceEntry[] = (() => {
  const eyesOrder: readonly FaceEyes[] = ['cyclops', 'bar', 'dots', 'tall', 'big']
  const topOrder: readonly FaceTop[] = ['i', 'hook', 'twin', 'dot', 'none']
  const picked: AgentFaceEntry[] = []
  const used = new Set<string>()

  for (let eIdx = 0; eIdx < eyesOrder.length; eIdx++) {
    const eyes = eyesOrder[eIdx]!
    for (let t = 0; t < 4; t++) {
      const top = topOrder[(t + eIdx) % topOrder.length]!
      const match = AGENT_FACES.find(
        (face) => face.attrs.eyes === eyes && face.attrs.top === top && !used.has(face.id),
      )
      if (match) {
        used.add(match.id)
        picked.push(match)
      }
    }
  }
  return picked
})()

/**
 * Anti-collision picker across the 300-face library for default new-agent faces and "Try your luck".
 * Prefers unused faces, and avoids repeating the current face, eye family, or accent color back-to-back.
 * Has zero dependency on the text classifier so non-editor consumers stay <6 KB gzipped.
 */
export function pickAntiCollisionAgentFace(
  options: {
    usedFaceIds?: readonly string[]
    recentAccents?: readonly string[]
    currentId?: string
    currentEyes?: FaceEyes
    currentAccent?: string
    random?: () => number
  } = {},
): { icon: string; background: string; face: AgentFaceEntry; palette: FacePalettePair } {
  const {
    usedFaceIds = [],
    recentAccents = [],
    currentId,
    currentEyes,
    currentAccent,
    random = Math.random,
  } = options

  let pool = AGENT_FACES.filter(
    (face) =>
      face.id !== currentId &&
      !usedFaceIds.includes(face.id) &&
      (!currentEyes || face.attrs.eyes !== currentEyes),
  )
  if (!pool.length) {
    pool = AGENT_FACES.filter((face) => face.id !== currentId && !usedFaceIds.includes(face.id))
  }
  if (!pool.length) {
    pool = AGENT_FACES.filter((face) => face.id !== currentId)
  }
  const face = pool[Math.floor(random() * pool.length)] ?? AGENT_FACES[0]!

  const recentSet = new Set(recentAccents.map((accent) => accent.toUpperCase()))
  let palettePool = FACE_PALETTES.filter(
    (pair) =>
      (!currentAccent || pair.accent.toUpperCase() !== currentAccent.toUpperCase()) &&
      !recentSet.has(pair.accent.toUpperCase()),
  )
  if (!palettePool.length) {
    palettePool = FACE_PALETTES.filter(
      (pair) => !currentAccent || pair.accent.toUpperCase() !== currentAccent.toUpperCase(),
    )
  }
  const palette = palettePool[Math.floor(random() * palettePool.length)] ?? FACE_PALETTES[0]!

  return {
    icon: formatAgentFaceIcon(face.id),
    background: palette.accent,
    face,
    palette,
  }
}

export function extractUsedAgentFaceIds(
  icons: Iterable<{ icon?: string | null; icon_background?: string | null }>,
): { usedFaceIds: string[]; recentAccents: string[] } {
  const usedFaceIds: string[] = []
  const recentAccents: string[] = []
  for (const item of icons) {
    const faceId = parseAgentFaceId(item.icon)
    if (faceId) {
      usedFaceIds.push(faceId)
      if (item.icon_background && recentAccents.length < 3) {
        recentAccents.push(item.icon_background)
      }
    }
  }
  return { usedFaceIds, recentAccents }
}
