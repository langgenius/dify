/**
 * Pure deterministic Agent Faces v5.2 specification.
 *
 * Mirrors `train/portable5.py` and `board/js/ifavatar5.js` from the external
 * Agent Faces v5.2 developer kit cell for cell: name normalization, FNV-1a +
 * Mulberry32 PRNG, attribute resolution, condition-vector summation in float32
 * order, hashed n-gram text classifier, 12-step mirrored MaskGIT sampling,
 * quality checks, and library fallback.
 *
 * Grid encoding: every generated avatar is a row-major 20×20 (`CELL_GRID_COUNT`
 * = 400) `Uint8Array` whose cells take one of 4 classes:
 * - `0`: background (`bg`)
 * - `1`: head / primary strokes (`ink`)
 * - `2`: body fill (`layer`, with `ink` checker dots at large render sizes)
 * - `3`: accent (`accent`, rendered as a circular dot when forming a 2×2 block)
 *
 * Bundled model tables and weights live under `web/public/agent-faces/`.
 * No DOM, network, or ONNX runtime dependencies live here so unit tests can
 * verify parity directly in Node / happy-dom.
 */

const PATCH_GRID_SIZE = 10
export const TOKEN_COUNT = 100
const TOKEN_VOCAB_SIZE = 256
const MASK_TOKEN = 256
export const CELL_GRID_SIZE = 20
export const CELL_GRID_COUNT = CELL_GRID_SIZE * CELL_GRID_SIZE

const ATTRS = ['eyes', 'top', 'mode', 'body_w'] as const
type AttrKey = (typeof ATTRS)[number]

const MIRROR: readonly number[] = Array.from(
  { length: TOKEN_COUNT },
  (_, p) =>
    Math.floor(p / PATCH_GRID_SIZE) * PATCH_GRID_SIZE +
    (PATCH_GRID_SIZE - 1 - (p % PATCH_GRID_SIZE)),
)

const FLIP: readonly number[] = Array.from({ length: TOKEN_VOCAB_SIZE }, (_, k) =>
  [1, 0, 3, 2].reduce((sum, j, i) => sum + (Math.floor(k / 4 ** i) % 4) * 4 ** j, 0),
)

const TEXT_ENCODER = new TextEncoder()
const SPACE_RUN = /[ \t\n\r\f\v\u00A0\u3000]+/g
const TEXT_PUNCT = new Set(' \t\n\r\f\v\u00A0\u3000，。、；：？！“”‘’（）《》【】—…·「」～')

export type AutoAvatarAttrs = {
  eyes: string
  top: string
  mode: string
  body_w: string
}

export type AutoAvatarGivenAttrs = Partial<AutoAvatarAttrs> & {
  weight?: string | null
  temp?: string | null
}

export type AutoAvatarSpec = {
  vocab: Record<AttrKey, string[]>
  shares: {
    eyes: number[]
    top: number[]
    body_w: number[]
  }
  p_frame: number
  src: number
  temperature: number
  noise: number
  steps: number
  keep: number[]
  tries: number
  tables: Record<'src' | AttrKey, number[][]>
}

export type AutoAvatarPalette = {
  bg: string
  ink: string
  accents: Array<{
    accent: string
    layer: string
  }>
}

type AutoAvatarTextHead = {
  key: 'eyes' | 'top' | 'weight' | 'temp'
  label: string
  classes: string[]
  offset: number
}

export type AutoAvatarTextModelRaw = {
  buckets: number
  scale: number
  heads: AutoAvatarTextHead[]
  bias: number[]
  margin: number[]
  weights_int8_b64: string
}

export type AutoAvatarTextModel = AutoAvatarTextModelRaw & {
  W: Int8Array
}

export type AutoAvatarTextRead = Partial<Record<'eyes' | 'top' | 'weight' | 'temp', string>>

export type AutoAvatarLibraryEntry = {
  id: string
  text?: string
  family?: string
  grid: string
  accent: string
  layer: string
  attrs: AutoAvatarAttrs
}

export type AutoAvatarLibrary = {
  bg: string
  ink: string
  avatars: AutoAvatarLibraryEntry[]
}

export type AutoAvatarRejectReason =
  | 'no_face'
  | 'specks'
  | 'broken_dot'
  | 'small_cut'
  | 'accent_face'

export type AutoAvatarResult = {
  name: string
  variant: number
  key: string
  attrs: AutoAvatarAttrs
  text: AutoAvatarTextRead
  temp?: string
  /** Row-major 20×20 grid of 4-class cells (`0` bg, `1` head, `2` body, `3` accent). */
  grid: Uint8Array
  tries?: Array<AutoAvatarRejectReason | null>
  bg: string
  ink: string
  accent: string
  layer: string
  engine: 'model' | 'library'
  id?: string
}

type LogitsEvaluator = (
  tokens: readonly number[],
  cond: Float32Array,
) => Promise<Float32Array | number[]>

// ---------------------------------------------------------------- portable hash & PRNG

function fnv1a(str: string): number {
  let h = 0x811c9dc5
  for (const b of TEXT_ENCODER.encode(str)) {
    h ^= b
    h = Math.imul(h, 0x01000193) >>> 0
  }
  return h >>> 0
}

/**
 * Normalize an entity name for seed hashing.
 *
 * Parity invariant: collapses ASCII/NBSP/ideographic whitespace runs and
 * lowercases ASCII `A`–`Z` only (not Unicode case-folding), matching
 * `train/portable5.py`.
 */
export function nameKey(name: string): string {
  return name
    .replace(SPACE_RUN, ' ')
    .replace(/^ | $/g, '')
    .replace(/[A-Z]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 32))
}

export function seedKey(name: string, variant = 0): string {
  const v = Number(variant)
  if (!Number.isInteger(v) || v < 0) throw new Error('variant must be an integer >= 0')
  const k = nameKey(name)
  return v === 0 ? k : `${k}#${v}`
}

function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), a | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** Combine optional role and description into the classifier's description input. */
export function buildAvatarDesc({
  role,
  description,
}: {
  role?: string | null
  description?: string | null
}): string {
  return [role?.trim(), description?.trim()].filter(Boolean).join(' ')
}

// ---------------------------------------------------------------- attributes & condition

function pickWeighted(values: readonly string[], shares: readonly number[], u: number): string {
  let acc = 0
  for (let i = 0; i < values.length; i++) {
    acc += shares[i] ?? 0
    if (u < acc) return values[i]!
  }
  return values[values.length - 1]!
}

/**
 * Resolve concrete avatar attributes from a seed key and optional classifier/manual hints.
 *
 * Parity invariants:
 * - Draws `u0..u3` unconditionally before branching so overriding one attribute
 *   never shifts the PRNG stream of downstream attributes.
 * - `mode === 'frame'` is valid only with `eyes === 'bar'` (and is never randomly
 *   selected when `weight === 'heavy'`); any other combination coerces to `'solid'`.
 */
export function resolve(
  spec: AutoAvatarSpec,
  key: string,
  given0: AutoAvatarGivenAttrs = {},
): AutoAvatarAttrs {
  const given: Partial<Record<string, string>> = {}
  for (const [k, v] of Object.entries(given0)) {
    if (v != null && v !== '' && v !== 'unk') given[k] = v
  }
  const rng = mulberry32(fnv1a(`attrs:${key}`))
  // Draw all 4 uniforms up front so given overrides do not shift later draws.
  const u0 = rng()
  const u1 = rng()
  const u2 = rng()
  const u3 = rng()
  const V = spec.vocab
  const S = spec.shares
  const weight = given.weight
  const eyes = given.eyes || pickWeighted(V.eyes, S.eyes, u0)
  const top = given.top || pickWeighted(V.top, S.top, u1)
  let mode =
    given.mode || (eyes === 'bar' && weight !== 'heavy' && u2 < spec.p_frame ? 'frame' : 'solid')
  const widths = weight === 'heavy' ? ['14', '16'] : weight === 'light' ? ['10', '12'] : V.body_w
  const body_w = String(
    given.body_w ||
      pickWeighted(
        widths,
        widths.map(() => 1 / widths.length),
        u3,
      ),
  )
  // v5.2 grammar restricts frame heads to bar eyes.
  if (mode === 'frame' && eyes !== 'bar') mode = 'solid'
  return { eyes, top, mode, body_w }
}

/**
 * Sum the source-blend and attribute embeddings in fixed float32 order (`Math.fround`)
 * to match the Python reference bit-for-bit.
 */
export function condVector(spec: AutoAvatarSpec, attrs: AutoAvatarAttrs): Float32Array {
  const T = spec.tables
  const src = spec.src
  const f = Math.fround
  const srcRow0 = T.src[0]!
  const srcRow1 = T.src[1]!
  const d = srcRow0.length
  const c = new Float32Array(d)
  const a0 = f(1 - src)
  const a1 = f(src)
  for (let i = 0; i < d; i++) c[i] = f(f(a0 * srcRow0[i]!) + f(a1 * srcRow1[i]!))
  for (const attr of ATTRS) {
    const idx = spec.vocab[attr].indexOf(String(attrs[attr]))
    const row = T[attr][idx]!
    for (let i = 0; i < d; i++) c[i] = f(c[i]! + row[i]!)
  }
  return c
}

// ---------------------------------------------------------------- text -> attributes

function textRuns(text: string): Array<['a' | 'o', string]> {
  const out: Array<['a' | 'o', string]> = []
  let cur = ''
  let kind: 'a' | 'o' | 'p' | null = null
  for (let ch of text) {
    if (ch >= 'A' && ch <= 'Z') ch = String.fromCharCode(ch.charCodeAt(0) + 32)
    const code = ch.codePointAt(0) ?? 0
    const k: 'a' | 'o' | 'p' =
      (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9')
        ? 'a'
        : code < 128 || TEXT_PUNCT.has(ch)
          ? 'p'
          : 'o'
    if (k !== kind && cur && (kind === 'a' || kind === 'o')) {
      out.push([kind, cur])
      cur = ''
    }
    kind = k
    if (k !== 'p') cur += ch
    else cur = ''
  }
  if (cur && (kind === 'a' || kind === 'o')) out.push([kind, cur])
  return out
}

function textFeatures(name: string, desc: string): string[] {
  const out: string[] = []
  const entries: Array<[string, string]> = [
    ['n', name || ''],
    ['d', desc || ''],
  ]
  for (const [pre, text] of entries) {
    for (const [kind, run] of textRuns(text)) {
      if (kind === 'a') {
        out.push(`w:${run}`, `${pre}w:${run}`)
        const s = `<${run}>`
        for (let i = 0; i + 3 <= s.length; i++) out.push(`g:${s.slice(i, i + 3)}`)
      } else {
        const chars = Array.from(run)
        for (const c of chars) out.push(`u:${c}`)
        for (const c of chars) out.push(`${pre}u:${c}`)
        for (let i = 0; i + 1 < chars.length; i++) out.push(`b:${chars[i]}${chars[i + 1]}`)
      }
    }
  }
  return out
}

export function textBuckets(
  tm: Pick<AutoAvatarTextModel, 'buckets'>,
  name: string,
  desc: string,
): number[] {
  const mask = tm.buckets - 1
  return [...new Set(textFeatures(name, desc).map((feat) => fnv1a(feat) & mask))].sort(
    (a, b) => a - b,
  )
}

/**
 * Predict optional semantic attributes (`eyes`, `top`, `weight`, `temp`) from name and description.
 *
 * Each head's `classes` array ends with the abstention label `'unk'`. The best-class
 * search intentionally stops at `seg.length - 1` so `'unk'` is never picked as `best`,
 * while the runner-up `rest` scans every other class including `'unk'` before checking
 * `tm.margin[k]`.
 */
export function readText(tm: AutoAvatarTextModel, name: string, desc: string): AutoAvatarTextRead {
  const nc = tm.bias.length
  const z = tm.bias.slice()
  for (const b of textBuckets(tm, name, desc)) {
    const base = b * nc
    for (let j = 0; j < nc; j++) z[j] = (z[j] ?? 0) + (tm.W[base + j] ?? 0)
  }
  const out: AutoAvatarTextRead = {}
  tm.heads.forEach((h, k) => {
    const seg = z.slice(h.offset, h.offset + h.classes.length)
    // Exclude the trailing 'unk' abstention class from candidate selection.
    let best = 0
    for (let j = 1; j < seg.length - 1; j++) {
      if ((seg[j] ?? -Infinity) > (seg[best] ?? -Infinity)) best = j
    }
    let rest = -Infinity
    seg.forEach((v, j) => {
      if (j !== best && v > rest) rest = v
    })
    out[h.key] =
      (seg[best] ?? -Infinity) - rest >= (tm.margin[k] ?? Infinity) ? h.classes[best] : 'unk'
  })
  return out
}

export function decodeTextModel(raw: AutoAvatarTextModelRaw): AutoAvatarTextModel {
  const binary = atob(raw.weights_int8_b64)
  const W = new Int8Array(binary.length)
  for (let i = 0; i < binary.length; i++) W[i] = (binary.charCodeAt(i) << 24) >> 24
  return { ...raw, W }
}

// ---------------------------------------------------------------- grids & quality checks

function tokensToGrid(tokens: readonly number[]): Uint8Array {
  const g = new Uint8Array(CELL_GRID_COUNT)
  for (let p = 0; p < TOKEN_COUNT; p++) {
    const raw = tokens[p] ?? MASK_TOKEN
    const v = raw === MASK_TOKEN ? 0 : raw
    const r = Math.floor(p / PATCH_GRID_SIZE)
    const c = p % PATCH_GRID_SIZE
    for (let q = 0; q < 4; q++) {
      g[(r * 2 + (q >> 1)) * CELL_GRID_SIZE + c * 2 + (q & 1)] = Math.floor(v / 4 ** q) % 4
    }
  }
  return g
}

/** 4-connected components on a 20×20 binary mask, discovered in row-major order. */
function findConnectedComponents(mask: Uint8Array): number[][] {
  const seen = new Uint8Array(CELL_GRID_COUNT)
  const out: number[][] = []
  for (let i = 0; i < CELL_GRID_COUNT; i++) {
    if (!mask[i] || seen[i]) continue
    const comp: number[] = []
    const stack = [i]
    seen[i] = 1
    while (stack.length) {
      const c = stack.pop()!
      comp.push(c)
      const y = Math.floor(c / CELL_GRID_SIZE)
      const x = c % CELL_GRID_SIZE
      const neighbors: Array<[number, number]> = [
        [y + 1, x],
        [y - 1, x],
        [y, x + 1],
        [y, x - 1],
      ]
      for (const [ny, nx] of neighbors) {
        const j = ny * CELL_GRID_SIZE + nx
        if (
          ny >= 0 &&
          ny < CELL_GRID_SIZE &&
          nx >= 0 &&
          nx < CELL_GRID_SIZE &&
          mask[j] &&
          !seen[j]
        ) {
          seen[j] = 1
          stack.push(j)
        }
      }
    }
    out.push(comp)
  }
  return out
}

/** Return the top-left `(row, col)` origin if `comp` forms a solid 2×2 square, otherwise `null`. */
function getTwoByTwoSquareOrigin(comp: readonly number[]): [number, number] | null {
  if (comp.length !== 4) return null
  let minY = CELL_GRID_SIZE
  let maxY = -1
  let minX = CELL_GRID_SIZE
  let maxX = -1
  for (const i of comp) {
    const y = Math.floor(i / CELL_GRID_SIZE)
    const x = i % CELL_GRID_SIZE
    if (y < minY) minY = y
    if (y > maxY) maxY = y
    if (x < minX) minX = x
    if (x > maxX) maxX = x
  }
  return maxY - minY === 1 && maxX - minX === 1 ? [minY, minX] : null
}

/**
 * Map every cell belonging to a valid 2×2 circular accent dot (class `3`) to the
 * dot's top-left `(row, col)` origin. Shared by quality checks and canvas rendering.
 */
export function findAccentDotOrigins(grid: Uint8Array): Map<number, [number, number]> {
  const dotAt = new Map<number, [number, number]>()
  for (const comp of findConnectedComponents(grid.map((v) => (v === 3 ? 1 : 0)))) {
    const origin = getTwoByTwoSquareOrigin(comp)
    if (origin) {
      for (const i of comp) dotAt.set(i, origin)
    }
  }
  return dotAt
}

function largestComponent(comps: readonly number[][]): number[] {
  return comps.reduce((best, comp) => (comp.length > best.length ? comp : best), comps[0]!)
}

function touchesBorder(comp: readonly number[]): boolean {
  return comp.some((i) => {
    const y = Math.floor(i / CELL_GRID_SIZE)
    const x = i % CELL_GRID_SIZE
    return y === 0 || x === 0 || y === CELL_GRID_SIZE - 1 || x === CELL_GRID_SIZE - 1
  })
}

function fillHoles(mask: Uint8Array): Uint8Array {
  const out = new Uint8Array(CELL_GRID_COUNT)
  for (const comp of findConnectedComponents(mask.map((v) => 1 - v))) {
    if (!touchesBorder(comp)) {
      for (const i of comp) out[i] = 1
    }
  }
  return mask.map((v, i) => (v || out[i] ? 1 : 0))
}

function hasFace(g3: Uint8Array): boolean {
  const fg = g3.map((v) => (v > 0 ? 1 : 0))
  const rows: number[] = []
  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    for (let x = 0; x < CELL_GRID_SIZE; x++) {
      if (fg[y * CELL_GRID_SIZE + x]) {
        rows.push(y)
        break
      }
    }
  }
  if (!rows.length) return false
  const r0 = rows[0]!
  const r1 = rows[rows.length - 1]!
  const end = Math.min(CELL_GRID_SIZE, r0 + Math.max(4, Math.trunc((r1 - r0) * 0.65)))
  const filled = fillHoles(fg)
  let holes = 0
  let emb = 0
  for (let y = r0; y < end; y++) {
    for (let x = 0; x < CELL_GRID_SIZE; x++) {
      const i = y * CELL_GRID_SIZE + x
      if (filled[i] && !fg[i]) holes++
      if (g3[i] === 2) {
        const n =
          (y > 0 && g3[i - CELL_GRID_SIZE] === 1 ? 1 : 0) +
          (y < CELL_GRID_SIZE - 1 && g3[i + CELL_GRID_SIZE] === 1 ? 1 : 0) +
          (x > 0 && g3[i - 1] === 1 ? 1 : 0) +
          (x < CELL_GRID_SIZE - 1 && g3[i + 1] === 1 ? 1 : 0)
        if (n >= 2) emb++
      }
    }
  }
  return holes >= 2 || emb >= 2
}

function open3(mask: Uint8Array): Uint8Array {
  const er = new Uint8Array(CELL_GRID_COUNT)
  const di = new Uint8Array(CELL_GRID_COUNT)
  const get = (a: Uint8Array, y: number, x: number) =>
    y >= 0 && y < CELL_GRID_SIZE && x >= 0 && x < CELL_GRID_SIZE
      ? (a[y * CELL_GRID_SIZE + x] ?? 0)
      : 0
  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    for (let x = 0; x < CELL_GRID_SIZE; x++) {
      let ok = 1
      for (let dy = -1; dy <= 1 && ok; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          if (!get(mask, y + dy, x + dx)) {
            ok = 0
            break
          }
        }
      }
      er[y * CELL_GRID_SIZE + x] = ok
    }
  }
  for (let y = 0; y < CELL_GRID_SIZE; y++) {
    for (let x = 0; x < CELL_GRID_SIZE; x++) {
      let any = 0
      for (let dy = -1; dy <= 1 && !any; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          if (get(er, y + dy, x + dx)) {
            any = 1
            break
          }
        }
      }
      di[y * CELL_GRID_SIZE + x] = any && mask[y * CELL_GRID_SIZE + x] ? 1 : 0
    }
  }
  return di
}

function silhouette(q: Uint8Array): Uint8Array | null {
  const comps = findConnectedComponents(q.map((v) => (v === 1 || v === 3 ? 1 : 0)))
  if (!comps.length) return null
  const m = new Uint8Array(CELL_GRID_COUNT)
  for (const i of largestComponent(comps)) m[i] = 1
  const inside = new Uint8Array(CELL_GRID_COUNT).fill(1)
  for (const comp of findConnectedComponents(m.map((v) => 1 - v))) {
    if (touchesBorder(comp)) {
      for (const i of comp) inside[i] = 0
    }
  }
  const s = findConnectedComponents(open3(inside))
  if (!s.length) return null
  const out = new Uint8Array(CELL_GRID_COUNT)
  for (const i of largestComponent(s)) out[i] = 1
  return out
}

/**
 * Validate a sampled 20×20 grid against the v5.2 quality filters, returning the
 * first failure reason or `null` when acceptable:
 * - `'no_face'`: upper face band has fewer than 2 enclosed eye holes and fewer than 2 embedded accent cells.
 * - `'specks'`: stray foreground component (head/body) smaller than 3 cells.
 * - `'broken_dot'`: any class-`3` accent component is not a clean 2×2 square.
 * - `'small_cut'`: background pinhole of ≤2 cells inside the opened head silhouette.
 * - `'accent_face'`: any class-`3` accent cell overlaps the opened head silhouette.
 */
export function reject(q: Uint8Array): AutoAvatarRejectReason | null {
  const g3 = q.map((v) => (v === 3 ? 2 : v > 0 ? 1 : 0))
  if (!hasFace(g3)) return 'no_face'
  if (findConnectedComponents(g3.map((v) => (v === 1 ? 1 : 0))).some((c) => c.length < 3))
    return 'specks'
  for (const c of findConnectedComponents(q.map((v) => (v === 3 ? 1 : 0)))) {
    if (!getTwoByTwoSquareOrigin(c)) return 'broken_dot'
  }
  const s = silhouette(q)
  if (s) {
    if (
      findConnectedComponents(q.map((v, i) => (s[i] && v === 0 ? 1 : 0))).some((c) => c.length <= 2)
    )
      return 'small_cut'
    if (q.some((v, i) => v === 3 && s[i])) return 'accent_face'
  }
  return null
}

// ---------------------------------------------------------------- sampling & palette

export async function sampleFromLogits(
  spec: AutoAvatarSpec,
  key: string,
  cond: Float32Array,
  getLogits: LogitsEvaluator,
): Promise<Uint8Array> {
  const { keep, steps, temperature, noise } = spec
  const rng = mulberry32(fnv1a(`model5:${key}`))
  const x = Array.from({ length: TOKEN_COUNT }, () => MASK_TOKEN)

  for (let t = 0; t < steps; t++) {
    const lg = await getLogits(x, cond)
    const cand = Array.from({ length: TOKEN_COUNT }, () => 0)
    const conf = Array.from({ length: TOKEN_COUNT }, () => 0)
    const z = new Float64Array(TOKEN_VOCAB_SIZE)
    const e = new Float64Array(TOKEN_VOCAB_SIZE)

    for (let p = 0; p < TOKEN_COUNT; p++) {
      let mx = -Infinity
      for (let j = 0; j < TOKEN_VOCAB_SIZE; j++) {
        const val = (lg[p * TOKEN_VOCAB_SIZE + j] ?? 0) / temperature
        z[j] = val
        if (val > mx) mx = val
      }
      let s = 0
      for (let j = 0; j < TOKEN_VOCAB_SIZE; j++) {
        const ev = Math.exp(z[j]! - mx)
        e[j] = ev
        s += ev
      }
      const u = rng()
      let acc = 0
      let k = TOKEN_VOCAB_SIZE - 1
      for (let j = 0; j < TOKEN_VOCAB_SIZE; j++) {
        acc += e[j]! / s
        if (u < acc) {
          k = j
          break
        }
      }
      cand[p] = k
      conf[p] = e[k]! / s
    }

    const gum = Array.from(
      { length: TOKEN_COUNT },
      () => -Math.log(-Math.log(Math.min(Math.max(rng(), 1e-9), 1 - 1e-9))),
    )
    const free: number[] = []
    for (let p = 0; p < TOKEN_COUNT; p++) {
      if (x[p] === MASK_TOKEN && p % PATCH_GRID_SIZE < PATCH_GRID_SIZE / 2) free.push(p)
    }
    const score = new Map(
      free.map((p) => [
        p,
        Math.log(Math.max(conf[p] ?? 0, 1e-9)) + (1 - (t + 1) / steps) * noise * (gum[p] ?? 0),
      ]),
    )
    free.sort((a, b) => (score.get(a) ?? 0) - (score.get(b) ?? 0) || a - b)
    for (const p of free.slice(keep[t] ?? 0)) {
      const token = cand[p]!
      const mirrorPos = MIRROR[p]!
      x[p] = token
      x[mirrorPos] = FLIP[token]!
    }
  }

  return tokensToGrid(x)
}

// `palette.json` defines 8 accents ordered as 4 warm entries [0..3] followed by 4 cool entries [4..7].
const WARM_ACCENT_INDICES = [0, 1, 2, 3] as const
const COOL_ACCENT_INDICES = [4, 5, 6, 7] as const

/**
 * Pick a deterministic accent/layer pair from `palette.accents`.
 * Assumes `palette.accents` follows the v5.2 layout of 4 warm colors `[0..3]`
 * followed by 4 cool colors `[4..7]`.
 */
export function pickAccentColor(
  palette: AutoAvatarPalette,
  key: string,
  temp?: string | null,
): { accent: string; layer: string } {
  const h = fnv1a(`model-color:${key}`)
  const idx =
    temp === 'warm'
      ? WARM_ACCENT_INDICES[h % 4]!
      : temp === 'cool'
        ? COOL_ACCENT_INDICES[h % 4]!
        : h % palette.accents.length
  return palette.accents[idx]!
}

export function generateFromLibrary(
  library: AutoAvatarLibrary,
  name: string,
  variant = 0,
): AutoAvatarResult {
  const key = seedKey(name, variant)
  const list = library.avatars
  const entry = list[fnv1a(`library:${key}`) % list.length]!
  const grid = Uint8Array.from(entry.grid, (ch) => Number(ch))
  return {
    name,
    variant,
    key,
    grid,
    bg: library.bg,
    ink: library.ink,
    accent: entry.accent,
    layer: entry.layer,
    attrs: entry.attrs,
    text: {},
    id: entry.id,
    engine: 'library',
  }
}
