import type { AgentFaceTextReadout } from './classifier'
import type { AgentFaceEntry } from './faces'
import type { FacePalettePair } from './palette'
import { fnv1a, readAgentFaceText } from './classifier'
import { AGENT_FACES } from './faces'
import { FACE_PALETTES } from './palette'

export type AgentFaceSeedText = {
  name?: string
  role?: string
  description?: string
}

export type MatchedAgentFace = {
  face: AgentFaceEntry
  palette: FacePalettePair
  readout: AgentFaceTextReadout
}

const SPACE_RUN = /[ \t\n\r\f\v\u00A0\u3000]+/g

function normalizeSeedKey(name: string, variant = 0): string {
  const normalized = name
    .replace(SPACE_RUN, ' ')
    .replace(/^ | $/g, '')
    .replace(/[A-Z]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 32))
  return variant === 0 ? normalized : `${normalized}#${variant}`
}

/**
 * Match a real model-generated face from the 300-face library using the semantic text readout
 * + deterministic FNV-1a seed + variant cycling ("same name, try another").
 * Kept separate from `selection.ts` so `text-attrs.json` is only bundled into the lazy editor chunk.
 */
export function matchAgentFaceForText({
  name = '',
  role,
  description,
  variant = 0,
  usedFaceIds = [],
}: AgentFaceSeedText & {
  variant?: number
  usedFaceIds?: readonly string[]
}): MatchedAgentFace {
  const desc = [role?.trim(), description?.trim()].filter(Boolean).join(' ')
  const readout = readAgentFaceText(name, desc)
  const key = normalizeSeedKey(name || desc || 'agent', variant)

  const wantEyes = readout.eyes && readout.eyes !== 'unk' ? readout.eyes : null
  const wantTop = readout.top && readout.top !== 'unk' ? readout.top : null
  const wantHeavy = readout.weight === 'heavy'
  const wantLight = readout.weight === 'light'

  const matchesWeight = (face: AgentFaceEntry) =>
    wantHeavy
      ? face.attrs.bodyW === '14' || face.attrs.bodyW === '16'
      : wantLight
        ? face.attrs.bodyW === '10' || face.attrs.bodyW === '12'
        : true

  let pool = AGENT_FACES.filter(
    (face) =>
      (!wantEyes || face.attrs.eyes === wantEyes) &&
      (!wantTop || face.attrs.top === wantTop) &&
      matchesWeight(face),
  )
  if (!pool.length) {
    pool = AGENT_FACES.filter(
      (face) =>
        (!wantEyes || face.attrs.eyes === wantEyes) && (!wantTop || face.attrs.top === wantTop),
    )
  }
  if (!pool.length && wantEyes) {
    pool = AGENT_FACES.filter((face) => face.attrs.eyes === wantEyes)
  }
  if (!pool.length) pool = [...AGENT_FACES]

  const unused = pool.filter((face) => !usedFaceIds.includes(face.id))
  const candidates = unused.length ? unused : pool
  const face = candidates[fnv1a(`agent-face:${key}`) % candidates.length]!

  const palettePool =
    readout.temp === 'warm'
      ? FACE_PALETTES.slice(0, 4)
      : readout.temp === 'cool'
        ? FACE_PALETTES.slice(4, 8)
        : FACE_PALETTES
  const palette = palettePool[fnv1a(`agent-face-color:${key}`) % palettePool.length]!

  return { face, palette, readout }
}

/**
 * Return up to `count` distinct semantically matched faces for the current agent text,
 * placing them silently at the top of the picker grid without adding text clutter.
 */
export function matchAgentFaceCandidates(
  seed: AgentFaceSeedText & { usedFaceIds?: readonly string[] },
  count = 4,
): MatchedAgentFace[] {
  const results: MatchedAgentFace[] = []
  const seen = new Set<string>()
  for (let variant = 0; variant < count * 4 && results.length < count; variant++) {
    const candidate = matchAgentFaceForText({ ...seed, variant })
    if (seen.has(candidate.face.id)) continue
    seen.add(candidate.face.id)
    results.push(candidate)
  }
  return results
}
