import type { AutoAvatarSpec } from '../spec'
import { installFakeApi, route } from '@/test/fake-api'
import { basePath } from '@/utils/var'
import { renderAutoAvatarDataUrl, renderAutoAvatarPngFile } from '../render'
import {
  createAutoAvatarGenerator,
  getAutoAvatarGenerator,
  resetAutoAvatarGeneratorCache,
} from '../runtime'

const travelConsultantGrid =
  '0000000000000000000000000033000033000000000000330000330000000000000000000000000000000011000011000000000000110000110000000000111111111111000000001111111111110000000011000000001100000000110111111011000000001101111110110000000011000000001100000000110000000011000000001100000000110000000011111111111100000000111111111111000000000000000000000000000022222222222200000000222222222222000000002222222222220000'
const botVariant1Grid =
  '0000000000000000000000000000000000000000000033011111103300000000330111111033000000000000000000000000000000111111110000000000011111111110000000001110000001110000000011110000111100000000111100001111000000001111000011110000000011111111111100000000001111111100000000000000111100000000000022222222222200000000222222222222000000002222222222220000000022222222222200000000222222222222000000002222222222220000'
const codeReviewerGrid =
  '0000000000000000000000000000033000000000000000000330000000000000000000000000000000000000011000000000000000000110000000000000111111111111000000001111111111110000000011111111111100000000111100001111000000001111000011110000000011110000111100000000111100001111000000001111111111110000000011111111111100000000111111111111000000001111111111110000000000000110000000000000222222222222000000022222222222222000'

const assetBase = `${basePath.replace(/\/$/, '')}/agent-faces`
const modelBase = `${assetBase}/model5`
const ortBase = `${assetBase}/vendor/ort`

async function loadRealStaticJson<T>(path: string): Promise<T> {
  const response = await fetch(path)
  if (!response.ok) throw new Error(`Failed to load ${path}: HTTP ${response.status}`)
  return (await response.json()) as T
}

async function loadRealStaticBytes(path: string): Promise<ArrayBuffer> {
  const response = await fetch(path)
  if (!response.ok) throw new Error(`Failed to load ${path}: HTTP ${response.status}`)
  return await response.arrayBuffer()
}

beforeEach(() => {
  resetAutoAvatarGeneratorCache()
})

describe('Agent Faces browser ONNX runtime', () => {
  it('serializes concurrent ONNX WASM inferences with cell-for-cell Python parity and encodes PNG dimensions', async () => {
    const generator = await createAutoAvatarGenerator()
    expect(generator.engine).toBe('model')
    expect(generator.reason).toBe('')

    const [travel, bot1, reviewer] = await Promise.all([
      generator.generate('Travel Consultant'),
      generator.generate('Bot', { variant: 1 }),
      generator.generate('Code Reviewer', {
        desc: '审查 PR，指出 bug 和风格问题',
      }),
    ])

    expect(Array.from(travel.grid).join('')).toBe(travelConsultantGrid)
    expect(travel.accent).toBe('#FE4648')
    expect(travel.tries).toEqual([null])

    expect(Array.from(bot1.grid).join('')).toBe(botVariant1Grid)
    expect(bot1.accent).toBe('#B498FF')

    expect(Array.from(reviewer.grid).join('')).toBe(codeReviewerGrid)
    expect(reviewer.attrs).toEqual({ eyes: 'cyclops', top: 'i', mode: 'solid', body_w: '14' })
    expect(reviewer.accent).toBe('#33B9FA')

    const dataUrl = renderAutoAvatarDataUrl(reviewer)
    expect(dataUrl).toMatch(/^data:image\/png;base64,/)
    const previewDims = await new Promise<{ w: number; h: number }>((resolve, reject) => {
      const img = new Image()
      img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight })
      img.onerror = () => reject(new Error('Preview PNG failed to decode'))
      img.src = dataUrl!
    })
    expect(previewDims).toEqual({ w: 160, h: 160 })

    const pngFile = await renderAutoAvatarPngFile(reviewer, 'reviewer.png')
    expect(pngFile).not.toBeNull()
    expect(pngFile!.name).toBe('reviewer.png')
    expect(pngFile!.type).toBe('image/png')

    const pngBytes = await pngFile!.arrayBuffer()
    const header = new Uint8Array(pngBytes.slice(0, 8))
    // Standard PNG magic header.
    expect(Array.from(header)).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
    // PNG IHDR chunk width (bytes 16..19) and height (bytes 20..23), big-endian uint32.
    const ihdr = new DataView(pngBytes)
    expect(ihdr.getUint32(16, false)).toBe(320)
    expect(ihdr.getUint32(20, false)).toBe(320)
  })

  it('falls back to library.json when loading maskgit_v52.onnx fails', async () => {
    const [cond, palette, textAttrs, library] = await Promise.all([
      loadRealStaticJson<AutoAvatarSpec>(`${modelBase}/cond.json`),
      loadRealStaticJson<unknown>(`${modelBase}/palette.json`),
      loadRealStaticJson<unknown>(`${modelBase}/text_attrs.json`),
      loadRealStaticJson<unknown>(`${modelBase}/library.json`),
    ])

    onTestFinished(
      installFakeApi({
        routes: [
          route('GET', 'origin', `${modelBase}/cond.json`, () => cond),
          route('GET', 'origin', `${modelBase}/palette.json`, () => palette),
          route('GET', 'origin', `${modelBase}/text_attrs.json`, () => textAttrs),
          route('GET', 'origin', `${modelBase}/library.json`, () => library),
          route(
            'GET',
            'origin',
            `${modelBase}/maskgit_v52.onnx`,
            () => new Response(null, { status: 500 }),
          ),
          route(
            'GET',
            'origin',
            `${ortBase}/ort-wasm-simd-threaded.wasm`,
            () => new Response(null, { status: 500 }),
          ),
        ],
      }),
    )

    const generator = await createAutoAvatarGenerator()
    expect(generator.engine).toBe('library')
    expect(generator.reason).toContain('HTTP 500')

    const face0 = await generator.generate('Research Agent')
    const face0Normalized = await generator.generate('  research   agent ')
    const face1 = await generator.generate('Research Agent', { variant: 1 })
    expect(face0.engine).toBe('library')
    expect(face0.grid).toHaveLength(400)
    expect(face0.id).toBe(face0Normalized.id)
    expect(face0.grid).toEqual(face0Normalized.grid)
    expect(face1.id).not.toBe(face0.id)
  })

  it('degrades to library.json if post-initialization ONNX inference fails', async () => {
    const [cond, palette, textAttrs, library, modelBytes, wasmBytes] = await Promise.all([
      loadRealStaticJson<AutoAvatarSpec>(`${modelBase}/cond.json`),
      loadRealStaticJson<unknown>(`${modelBase}/palette.json`),
      loadRealStaticJson<unknown>(`${modelBase}/text_attrs.json`),
      loadRealStaticJson<unknown>(`${modelBase}/library.json`),
      loadRealStaticBytes(`${modelBase}/maskgit_v52.onnx`),
      loadRealStaticBytes(`${ortBase}/ort-wasm-simd-threaded.wasm`),
    ])

    // Corrupt only the condition-vector width so session initialization succeeds
    // while the first `session.run(...)` call throws a real ONNX dimension error.
    const mismatchedCond: AutoAvatarSpec = {
      ...cond,
      tables: {
        ...cond.tables,
        src: cond.tables.src.map((row) => row.slice(0, 1)),
        eyes: cond.tables.eyes.map((row) => row.slice(0, 1)),
        top: cond.tables.top.map((row) => row.slice(0, 1)),
        mode: cond.tables.mode.map((row) => row.slice(0, 1)),
        body_w: cond.tables.body_w.map((row) => row.slice(0, 1)),
      },
    }

    onTestFinished(
      installFakeApi({
        routes: [
          route('GET', 'origin', `${modelBase}/cond.json`, () => mismatchedCond),
          route('GET', 'origin', `${modelBase}/palette.json`, () => palette),
          route('GET', 'origin', `${modelBase}/text_attrs.json`, () => textAttrs),
          route('GET', 'origin', `${modelBase}/library.json`, () => library),
          route(
            'GET',
            'origin',
            `${modelBase}/maskgit_v52.onnx`,
            () => new Response(modelBytes.slice(0)),
          ),
          route(
            'GET',
            'origin',
            `${ortBase}/ort-wasm-simd-threaded.wasm`,
            () => new Response(wasmBytes.slice(0)),
          ),
        ],
      }),
    )

    const generator = await createAutoAvatarGenerator()
    expect(generator.engine).toBe('model')
    expect(generator.reason).toBe('')

    const fallback = await generator.generate('Research Agent')
    expect(generator.engine).toBe('library')
    expect(generator.reason).toMatch(/cond|dimension/i)
    expect(fallback.engine).toBe('library')
    expect(fallback.grid).toHaveLength(400)

    const next = await generator.generate('Research Agent', { variant: 1 })
    expect(next.engine).toBe('library')
    expect(next.id).not.toBe(fallback.id)
  })

  it('caches an initial load failure for passive calls and recovers with retryOnFailure', async () => {
    const library = await loadRealStaticJson<unknown>(`${modelBase}/library.json`)
    const fake = installFakeApi({
      routes: [
        route('GET', 'origin', `${modelBase}/cond.json`, () => new Response(null, { status: 404 })),
        route(
          'GET',
          'origin',
          `${modelBase}/palette.json`,
          () => new Response(null, { status: 404 }),
        ),
        route(
          'GET',
          'origin',
          `${modelBase}/text_attrs.json`,
          () => new Response(null, { status: 404 }),
        ),
        route(
          'GET',
          'origin',
          `${modelBase}/library.json`,
          () => new Response(null, { status: 404 }),
        ),
      ],
    })
    onTestFinished(fake)

    expect(await getAutoAvatarGenerator()).toBeNull()

    // Once assets become reachable, passive calls still observe the cached failure without refetching.
    fake.use({
      routes: [route('GET', 'origin', `${modelBase}/library.json`, () => library)],
    })
    const recoveredLibrarySpy = fake.route('GET', 'origin', `${modelBase}/library.json`)
    expect(await getAutoAvatarGenerator()).toBeNull()
    expect(recoveredLibrarySpy).not.toHaveBeenCalled()

    // Explicit retry clears the failure cache and loads the fallback library cleanly.
    const recovered = await getAutoAvatarGenerator({ retryOnFailure: true })
    expect(recoveredLibrarySpy).toHaveBeenCalledOnce()
    expect(recovered).not.toBeNull()
    expect(recovered!.engine).toBe('library')
    const face = await recovered!.generate('Recovered Agent')
    expect(face.engine).toBe('library')
    expect(face.grid).toHaveLength(400)
  })
})
