import type { FacePaletteId, FacePalettePair } from './palette'
import { PACKED_FACE_GRIDS_B64, PACKED_FACE_META } from './faces-packed'
import { FACE_PALETTES, resolveFacePalette } from './palette'

const CELL_GRID_SIZE = 20
const CELL_GRID_COUNT = CELL_GRID_SIZE * CELL_GRID_SIZE
const HALF_WIDTH = CELL_GRID_SIZE / 2
const BYTES_PER_FACE = (HALF_WIDTH * CELL_GRID_SIZE) / 4 // 50 bytes

const EYES_BY_INDEX = ['cyclops', 'bar', 'tall', 'big', 'dots'] as const
const TOP_BY_INDEX = ['i', 'twin', 'dot', 'hook', 'none'] as const

type FaceEyes = (typeof EYES_BY_INDEX)[number]
type FaceTop = (typeof TOP_BY_INDEX)[number]

export type AgentFaceId = `f${string}`

const AGENT_FACE_PREFIX = 'face:' as const
export type AgentFaceIcon =
  | `${typeof AGENT_FACE_PREFIX}${AgentFaceId}`
  | `${typeof AGENT_FACE_PREFIX}${AgentFaceId}:${FacePaletteId}`

type AgentFaceAttrs = {
  readonly eyes: FaceEyes
  readonly top: FaceTop
}

type CompiledFaceGeometry = {
  readonly headPath: string
  readonly bodyPath: string
  readonly dotsPath: string
  readonly accentPath: string
  readonly tinyViewBox: string
}

export type AgentFaceEntry = {
  readonly id: AgentFaceId
  readonly attrs: AgentFaceAttrs
  readonly defaultPalette: FacePalettePair
  readonly geometry: CompiledFaceGeometry
}

function decodeBase64Bytes(b64: string): Uint8Array {
  const binary = atob(b64)
  const out = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i)
  return out
}

function unpackSymmetricFaceGrid(packedBytes: Uint8Array, faceIndex: number): Uint8Array {
  const grid = new Uint8Array(CELL_GRID_COUNT)
  const base = faceIndex * BYTES_PER_FACE
  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    const rowOffset = y * CELL_GRID_SIZE
    for (let x = 0; x < HALF_WIDTH; x++) {
      const cellIdx = y * HALF_WIDTH + x
      const byteVal = packedBytes[base + (cellIdx >> 2)] ?? 0
      const v = (byteVal >> ((cellIdx & 3) * 2)) & 3
      grid[rowOffset + x] = v
      grid[rowOffset + (CELL_GRID_SIZE - 1 - x)] = v
    }
  }
  return grid
}

/**
 * Compiles a 20×20 4-class grid into merged horizontal-run SVG `<path>` strings
 * plus circles for the 2×2 Dify `i`-dots.
 */
function compileFaceGeometry(grid: Uint8Array): CompiledFaceGeometry {
  let by0 = CELL_GRID_SIZE
  let bx0 = CELL_GRID_SIZE
  let minX = CELL_GRID_SIZE
  let maxX = 0
  let minY = CELL_GRID_SIZE
  let maxY = 0

  for (let i = 0; i < CELL_GRID_COUNT; i++) {
    const v = grid[i]
    const y = Math.floor(i / CELL_GRID_SIZE)
    const x = i % CELL_GRID_SIZE
    if (v === 2) {
      if (y < by0) by0 = y
      if (x < bx0) bx0 = x
    } else if (v === 1 || v === 3) {
      if (x < minX) minX = x
      if (x > maxX) maxX = x
      if (y < minY) minY = y
      if (y > maxY) maxY = y
    }
  }

  const headRuns: string[] = []
  const bodyRuns: string[] = []
  const checkerDots: string[] = []
  const accentDots: string[] = []

  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    const rowOffset = y * CELL_GRID_SIZE
    let x = 0
    while (x < CELL_GRID_SIZE) {
      const v = grid[rowOffset + x]
      if (v === 1 || v === 2) {
        const startX = x
        while (x < CELL_GRID_SIZE && grid[rowOffset + x] === v) {
          if (v === 2 && (y - by0 + x - bx0) % 2 === 0) {
            checkerDots.push(`M${x + 0.25} ${y + 0.25}h0.5v0.5h-0.5z`)
          }
          x++
        }
        const run = `M${startX} ${y}h${x - startX}v1h-${x - startX}z`
        if (v === 1) headRuns.push(run)
        else bodyRuns.push(run)
        continue
      }

      // Accents are always separate 2×2 dots; draw each one from its top left cell.
      if (v === 3 && grid[rowOffset + x - 1] !== 3 && grid[rowOffset + x - CELL_GRID_SIZE] !== 3)
        accentDots.push(`M${x} ${y + 1}a1 1 0 1 0 2 0a1 1 0 1 0-2 0z`)
      x++
    }
  }

  const w = maxX - minX + 1
  const h = maxY - minY + 1
  const size = Math.max(w, h, 12) + 2
  const cx = (minX + maxX + 1) / 2
  const cy = (minY + maxY + 1) / 2

  return {
    headPath: headRuns.join(''),
    bodyPath: bodyRuns.join(''),
    dotsPath: checkerDots.join(''),
    accentPath: accentDots.join(''),
    tinyViewBox: `${cx - size / 2} ${cy - size / 2} ${size} ${size}`,
  }
}

type AgentFaceRegistry = {
  readonly list: readonly AgentFaceEntry[]
  readonly byId: ReadonlyMap<string, AgentFaceEntry>
}

let cachedRegistry: AgentFaceRegistry | null = null

/**
 * Lazily decodes and compiles the 300-face dataset on first real Agent Face use,
 * keeping ordinary emoji/image `AppIcon` renders completely free of decode work.
 */
function getAgentFaceRegistry(): AgentFaceRegistry {
  if (cachedRegistry) return cachedRegistry
  const packedBytes = decodeBase64Bytes(PACKED_FACE_GRIDS_B64)
  const list: AgentFaceEntry[] = PACKED_FACE_META.map((packed, index) => {
    const grid = unpackSymmetricFaceGrid(packedBytes, index)
    return {
      id: `f${String(index).padStart(3, '0')}`,
      attrs: {
        eyes: EYES_BY_INDEX[packed >> 6]!,
        top: TOP_BY_INDEX[(packed >> 3) & 7]!,
      },
      defaultPalette: FACE_PALETTES[packed & 7]!,
      geometry: compileFaceGeometry(grid),
    }
  })
  const byId = new Map<string, AgentFaceEntry>(list.map((face) => [face.id, face] as const))
  cachedRegistry = { list, byId }
  return cachedRegistry
}

export type ParsedAgentFaceIcon = {
  readonly face: AgentFaceEntry
  readonly palette?: FacePalettePair
}

export function isAgentFaceIcon(icon?: string | null): boolean {
  return !!icon?.startsWith(AGENT_FACE_PREFIX)
}

export function getAgentFaces(): readonly AgentFaceEntry[] {
  return getAgentFaceRegistry().list
}

export function getAgentFaceById(id: AgentFaceId): AgentFaceEntry | undefined {
  return getAgentFaceRegistry().byId.get(id)
}

export function parseAgentFaceIcon(icon?: string | null): ParsedAgentFaceIcon | undefined {
  if (!icon?.startsWith(AGENT_FACE_PREFIX)) return undefined
  const rest = icon.slice(AGENT_FACE_PREFIX.length)
  const separatorIndex = rest.indexOf(':')
  if (separatorIndex === -1) {
    const face = getAgentFaceRegistry().byId.get(rest)
    return face ? { face } : undefined
  }
  const id = rest.slice(0, separatorIndex)
  const paletteToken = rest.slice(separatorIndex + 1)
  if (!paletteToken || paletteToken.includes(':')) return undefined
  const face = getAgentFaceRegistry().byId.get(id)
  if (!face) return undefined
  return { face, palette: resolveFacePalette(paletteToken) }
}

export function getAgentFaceByIcon(icon?: string | null): AgentFaceEntry | undefined {
  return parseAgentFaceIcon(icon)?.face
}

export function formatAgentFaceIcon(id: AgentFaceId, paletteId?: FacePaletteId): AgentFaceIcon {
  if (!paletteId) return `${AGENT_FACE_PREFIX}${id}`
  const face = getAgentFaceById(id)
  if (face && face.defaultPalette.id === paletteId) return `${AGENT_FACE_PREFIX}${id}`
  return `${AGENT_FACE_PREFIX}${id}:${paletteId}`
}
