/**
 * Browser ONNX WASM runtime loader for Agent Faces v5.2.
 *
 * Lazily loads static assets under `${basePath}/agent-faces/` on first use and
 * caches the initialized generator for the browser session. When ONNX/WASM is
 * unavailable—or if a post-initialization inference call fails—the generator
 * degrades to the 300-face deterministic library in `library.json`.
 * If static assets themselves cannot be reached (for example in offline or bare
 * unit-test environments), `getAutoAvatarGenerator()` resolves to `null` so
 * creation dialogs keep their default icon cleanly.
 */

import type {
  AutoAvatarLibrary,
  AutoAvatarPalette,
  AutoAvatarRejectReason,
  AutoAvatarResult,
  AutoAvatarSpec,
  AutoAvatarTextModel,
  AutoAvatarTextModelRaw,
  AutoAvatarTextRead,
} from './spec'
import { basePath } from '@/utils/var'
import {
  CELL_GRID_COUNT,
  condVector,
  decodeTextModel,
  generateFromLibrary,
  pickAccentColor,
  readText,
  reject,
  resolve,
  sampleFromLogits,
  seedKey,
  TOKEN_COUNT,
} from './spec'

type OrtTensor = {
  readonly data: Float32Array
}

type OrtInferenceSession = {
  run: (feeds: Record<string, unknown>) => Promise<{ logits: OrtTensor }>
}

type OrtModule = {
  env: {
    wasm: {
      wasmPaths?: string
      wasmBinary?: ArrayBuffer
    }
  }
  Tensor: new (
    type: 'int64' | 'float32',
    data: BigInt64Array | Float32Array,
    dims: number[],
  ) => unknown
  InferenceSession: {
    create: (
      bytes: Uint8Array,
      options: { executionProviders: string[] },
    ) => Promise<OrtInferenceSession>
  }
}

type AutoAvatarGenerateOptions = {
  /** Non-negative shuffle variant index (defaults to `0`). */
  variant?: number
  /**
   * Optional semantic context (such as combined role + description via `buildAvatarDesc`).
   * When non-null (including `''`), runs the hashed n-gram text classifier on `(name, desc)`.
   * When omitted or `null`, skips text classification and resolves attributes from the seed key alone.
   */
  desc?: string | null
}

export type AutoAvatarGenerator = {
  /** Active backend; degrades from `'model'` to `'library'` if ONNX init or inference fails. */
  readonly engine: 'model' | 'library'
  /** Diagnostic message when degraded to `'library'`; empty string while running on `'model'`. */
  readonly reason: string
  /** Deterministically generate a 20×20 Agent Face grid (serialized across concurrent WASM calls). */
  generate: (name: string, options?: AutoAvatarGenerateOptions) => Promise<AutoAvatarResult>
}

function getDefaultBaseUrl(): string {
  const normalizedBasePath = basePath.replace(/\/$/, '')
  const origin =
    typeof globalThis.location?.href === 'string' && globalThis.location.href
      ? globalThis.location.href
      : 'http://localhost/'
  return new URL(`${normalizedBasePath}/agent-faces/`, origin).href
}

async function fetchStaticJson<T>(url: string): Promise<T> {
  // oxlint-disable-next-line no-restricted-globals -- Static same-origin model tables under public/agent-faces/ are not API endpoints.
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`)
  return (await response.json()) as T
}

async function fetchStaticBytes(url: string): Promise<Uint8Array> {
  // oxlint-disable-next-line no-restricted-globals -- Static same-origin ONNX/WASM binaries under public/agent-faces/ are not API endpoints.
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`)
  return new Uint8Array(await response.arrayBuffer())
}

async function loadOrtRuntime(baseUrl: string): Promise<OrtModule> {
  const ortUrl = new URL('vendor/ort/ort.wasm.min.mjs', baseUrl).href
  const mod = (await import(/* @vite-ignore */ /* webpackIgnore: true */ ortUrl)) as OrtModule
  return mod
}

export async function createAutoAvatarGenerator(): Promise<AutoAvatarGenerator> {
  const baseUrl = getDefaultBaseUrl()
  const modelBase = new URL('model5/', baseUrl).href
  const [spec, palette, textModelRaw, library] = await Promise.all([
    fetchStaticJson<AutoAvatarSpec>(new URL('cond.json', modelBase).href).catch(() => null),
    fetchStaticJson<AutoAvatarPalette>(new URL('palette.json', modelBase).href).catch(() => null),
    fetchStaticJson<AutoAvatarTextModelRaw>(new URL('text_attrs.json', modelBase).href).catch(
      () => null,
    ),
    fetchStaticJson<AutoAvatarLibrary>(new URL('library.json', modelBase).href).catch(() => null),
  ])

  const textModel: AutoAvatarTextModel | null = textModelRaw ? decodeTextModel(textModelRaw) : null

  let session: OrtInferenceSession | null = null
  let ort: OrtModule | null = null
  let engine: 'model' | 'library' = 'library'
  let reason = ''

  if (spec && palette) {
    try {
      const wasmBase = new URL('vendor/ort/', baseUrl).href
      const [modelBytes, wasmBytes] = await Promise.all([
        fetchStaticBytes(new URL('maskgit_v52.onnx', modelBase).href),
        fetchStaticBytes(new URL('ort-wasm-simd-threaded.wasm', wasmBase).href).catch(() => null),
      ])

      ort = await loadOrtRuntime(baseUrl)
      ort.env.wasm.wasmPaths = wasmBase

      if (wasmBytes) ort.env.wasm.wasmBinary = wasmBytes.buffer as ArrayBuffer

      session = await ort.InferenceSession.create(modelBytes, { executionProviders: ['wasm'] })
      engine = 'model'
    } catch (error) {
      reason = error instanceof Error ? error.message : String(error)
    }
  }

  if (engine !== 'model' && !library) {
    throw new Error(reason || 'Agent Faces model and fallback library could not be loaded')
  }

  const runLogits = async (
    tokens: readonly number[],
    cond: Float32Array,
  ): Promise<Float32Array> => {
    if (!session || !ort) throw new Error('ONNX session is not initialized')
    const output = await session.run({
      tokens: new ort.Tensor(
        'int64',
        BigInt64Array.from(tokens, (v) => BigInt(v)),
        [1, TOKEN_COUNT],
      ),
      cond: new ort.Tensor('float32', cond, [1, cond.length]),
    })
    return output.logits.data
  }

  const generateNow = async (
    name: string,
    { variant = 0, desc = null }: AutoAvatarGenerateOptions = {},
  ): Promise<AutoAvatarResult> => {
    // Validate `variant` before dispatching so caller argument errors never trigger engine degradation.
    const key = seedKey(name, variant)

    if (engine === 'model' && spec && palette) {
      try {
        const read: AutoAvatarTextRead =
          textModel && desc != null ? readText(textModel, name, desc) : {}
        const resolvedAttrs = resolve(spec, key, read)
        const cond = condVector(spec, resolvedAttrs)
        const tries: Array<AutoAvatarRejectReason | null> = []

        let grid: Uint8Array = new Uint8Array(CELL_GRID_COUNT)
        for (let r = 0; r < spec.tries; r++) {
          grid = await sampleFromLogits(spec, r === 0 ? key : `${key}~${r}`, cond, runLogits)
          const why = reject(grid)
          tries.push(why)
          if (why === null) break
        }

        const temp = read.temp
        const accentColors = pickAccentColor(palette, key, temp)

        return {
          name,
          variant,
          key,
          attrs: resolvedAttrs,
          text: read,
          temp: temp && temp !== 'unk' ? temp : undefined,
          grid,
          tries,
          bg: palette.bg,
          ink: palette.ink,
          accent: accentColors.accent,
          layer: accentColors.layer,
          engine: 'model',
        }
      } catch (error) {
        reason = error instanceof Error ? error.message : String(error)
        engine = 'library'
        session = null
        if (!library) throw error
      }
    }

    if (!library) throw new Error(reason || 'Fallback library is unavailable')
    return generateFromLibrary(library, name, variant)
  }

  // ONNX Runtime Web WASM runs one inference per session at a time.
  let queue: Promise<unknown> = Promise.resolve()
  const generate = (
    name: string,
    options?: AutoAvatarGenerateOptions,
  ): Promise<AutoAvatarResult> => {
    const job = queue.then(() => generateNow(name, options))
    queue = job.catch(() => undefined)
    return job
  }

  return {
    get engine() {
      return engine
    },
    get reason() {
      return reason
    },
    generate,
  }
}

type CachedGeneratorEntry = {
  promise: Promise<AutoAvatarGenerator | null>
  failed: boolean
}

const generatorCacheByFetch = new WeakMap<typeof globalThis.fetch, CachedGeneratorEntry>()

/**
 * Return the cached browser generator, loading static assets lazily on first call.
 * Keyed on `globalThis.fetch` so the singleton persists for the browser session while
 * automatically isolating environments that swap the fetch transport.
 * Pass `retryOnFailure: true` on explicit user triggers (e.g. clicking Regenerate)
 * to retry after an earlier asset fetch failure.
 */
export function getAutoAvatarGenerator(
  options: { retryOnFailure?: boolean } = {},
): Promise<AutoAvatarGenerator | null> {
  // oxlint-disable-next-line no-restricted-properties -- Key the static-asset singleton cache on the active fetch transport.
  const fetchFn = globalThis.fetch
  const existing = generatorCacheByFetch.get(fetchFn)
  if (existing && !(options.retryOnFailure && existing.failed)) return existing.promise

  const entry: CachedGeneratorEntry = {
    failed: false,
    promise: createAutoAvatarGenerator().catch(() => {
      entry.failed = true
      return null
    }),
  }
  generatorCacheByFetch.set(fetchFn, entry)
  return entry.promise
}
