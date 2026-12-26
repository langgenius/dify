import type { FacePaletteIndex } from './palette'
import { PACKED_FACE_GRIDS_B64, PACKED_FACE_META } from './faces-packed'
import { toFacePaletteIndex } from './palette'

export const CELL_GRID_SIZE = 20
export const CELL_GRID_COUNT = CELL_GRID_SIZE * CELL_GRID_SIZE
const HALF_WIDTH = CELL_GRID_SIZE / 2
const BYTES_PER_FACE = (HALF_WIDTH * CELL_GRID_SIZE) / 4 // 50 bytes

export const EYES_BY_INDEX = ['cyclops', 'bar', 'tall', 'big', 'dots'] as const
export const TOP_BY_INDEX = ['i', 'twin', 'dot', 'hook', 'none'] as const
export const MODE_BY_INDEX = ['solid', 'frame'] as const
export const BODY_W_BY_INDEX = ['10', '12', '14', '16'] as const

export type FaceEyes = (typeof EYES_BY_INDEX)[number]
export type FaceTop = (typeof TOP_BY_INDEX)[number]
export type FaceMode = (typeof MODE_BY_INDEX)[number]
export type FaceBodyWidth = (typeof BODY_W_BY_INDEX)[number]

export type AgentFaceId = (typeof PACKED_FACE_META)[number][0]

export const AGENT_FACE_PREFIX = 'face:' as const
export type AgentFaceIcon = `${typeof AGENT_FACE_PREFIX}${AgentFaceId}`

const EYES_SET: ReadonlySet<string> = new Set(EYES_BY_INDEX)
const TOP_SET: ReadonlySet<string> = new Set(TOP_BY_INDEX)

export function isFaceEyes(value: string): value is FaceEyes {
  return EYES_SET.has(value)
}

export function isFaceTop(value: string): value is FaceTop {
  return TOP_SET.has(value)
}

export type AgentFaceAttrs = {
  readonly eyes: FaceEyes
  readonly top: FaceTop
  readonly mode: FaceMode
  readonly bodyW: FaceBodyWidth
}

export type CompiledFaceGeometry = {
  readonly headPath: string
  readonly bodyPath: string
  readonly dotsPath: string
  readonly accentRectsPath: string
  readonly accentDots: ReadonlyArray<readonly [cx: number, cy: number]>
  readonly tinyViewBox: string
}

export type AgentFaceEntry = {
  readonly id: AgentFaceId
  readonly attrs: AgentFaceAttrs
  readonly defaultPaletteIndex: FacePaletteIndex
  readonly geometry: CompiledFaceGeometry
}

function decodeBase64Bytes(b64: string): Uint8Array {
  const binary = atob(b64)
  const out = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i)
  return out
}

export function unpackSymmetricFaceGrid(packedBytes: Uint8Array, faceIndex: number): Uint8Array {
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

function findAccentDotOrigins(grid: Uint8Array): Map<number, readonly [number, number]> {
  const seen = new Uint8Array(CELL_GRID_COUNT)
  const dotAt = new Map<number, readonly [number, number]>()

  for (let i = 0; i < CELL_GRID_COUNT; i++) {
    if (grid[i] !== 3 || seen[i]) continue
    const comp: number[] = []
    const stack = [i]
    seen[i] = 1
    while (stack.length) {
      const c = stack.pop()
      if (c === undefined) break
      comp.push(c)
      const y = Math.floor(c / CELL_GRID_SIZE)
      const x = c % CELL_GRID_SIZE
      if (y + 1 < CELL_GRID_SIZE && grid[c + CELL_GRID_SIZE] === 3 && !seen[c + CELL_GRID_SIZE]) {
        seen[c + CELL_GRID_SIZE] = 1
        stack.push(c + CELL_GRID_SIZE)
      }
      if (y > 0 && grid[c - CELL_GRID_SIZE] === 3 && !seen[c - CELL_GRID_SIZE]) {
        seen[c - CELL_GRID_SIZE] = 1
        stack.push(c - CELL_GRID_SIZE)
      }
      if (x + 1 < CELL_GRID_SIZE && grid[c + 1] === 3 && !seen[c + 1]) {
        seen[c + 1] = 1
        stack.push(c + 1)
      }
      if (x > 0 && grid[c - 1] === 3 && !seen[c - 1]) {
        seen[c - 1] = 1
        stack.push(c - 1)
      }
    }

    if (comp.length !== 4) continue
    let minY = CELL_GRID_SIZE
    let maxY = 0
    let minX = CELL_GRID_SIZE
    let maxX = 0
    for (const cell of comp) {
      const y = Math.floor(cell / CELL_GRID_SIZE)
      const x = cell % CELL_GRID_SIZE
      if (y < minY) minY = y
      if (y > maxY) maxY = y
      if (x < minX) minX = x
      if (x > maxX) maxX = x
    }
    if (maxY - minY === 1 && maxX - minX === 1) {
      const origin = [minY, minX] as const
      for (const cell of comp) dotAt.set(cell, origin)
    }
  }
  return dotAt
}

/**
 * Compiles a 20×20 4-class grid into merged horizontal-run SVG `<path>` strings
 * plus circular 2×2 Dify `i`-dot coordinates, reducing each avatar to ≤5 SVG nodes.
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

  const dotOrigins = findAccentDotOrigins(grid)
  const headRuns: string[] = []
  const bodyRuns: string[] = []
  const checkerDots: string[] = []
  const accentRects: string[] = []
  const accentDots: Array<readonly [number, number]> = []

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

      if (v === 3) {
        const origin = dotOrigins.get(rowOffset + x)
        if (origin) {
          if (origin[0] === y && origin[1] === x) accentDots.push([x + 1, y + 1])
        } else {
          accentRects.push(`M${x} ${y}h1v1h-1z`)
        }
      }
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
    accentRectsPath: accentRects.join(''),
    accentDots,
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
  const list: AgentFaceEntry[] = PACKED_FACE_META.map(([id, packed], index) => {
    const grid = unpackSymmetricFaceGrid(packedBytes, index)
    return {
      id,
      attrs: {
        eyes: EYES_BY_INDEX[(packed >> 10) & 7] ?? 'cyclops',
        top: TOP_BY_INDEX[(packed >> 7) & 7] ?? 'i',
        mode: MODE_BY_INDEX[(packed >> 6) & 1] ?? 'solid',
        bodyW: BODY_W_BY_INDEX[(packed >> 4) & 3] ?? '12',
      },
      defaultPaletteIndex: toFacePaletteIndex(packed & 7),
      geometry: compileFaceGeometry(grid),
    }
  })
  const byId = new Map<string, AgentFaceEntry>(list.map((face) => [face.id, face] as const))
  cachedRegistry = { list, byId }
  return cachedRegistry
}

export function getAgentFaces(): readonly AgentFaceEntry[] {
  return getAgentFaceRegistry().list
}

export function getAgentFaceById(id: AgentFaceId): AgentFaceEntry | undefined {
  return getAgentFaceRegistry().byId.get(id)
}

export function parseAgentFaceId(icon?: string | null): AgentFaceId | undefined {
  if (!icon?.startsWith(AGENT_FACE_PREFIX)) return undefined
  const entry = getAgentFaceRegistry().byId.get(icon.slice(AGENT_FACE_PREFIX.length))
  return entry?.id
}

export function getAgentFaceByIcon(icon?: string | null): AgentFaceEntry | undefined {
  if (!icon?.startsWith(AGENT_FACE_PREFIX)) return undefined
  return getAgentFaceRegistry().byId.get(icon.slice(AGENT_FACE_PREFIX.length))
}

export function formatAgentFaceIcon(id: AgentFaceId): AgentFaceIcon {
  return `${AGENT_FACE_PREFIX}${id}`
}
