import type {
  AutoAvatarLibrary,
  AutoAvatarPalette,
  AutoAvatarSpec,
  AutoAvatarTextModelRaw,
} from '../spec'
import condJson from '@/public/agent-faces/model5/cond.json'
import libraryJson from '@/public/agent-faces/model5/library.json'
import paletteJson from '@/public/agent-faces/model5/palette.json'
import textAttrsJson from '@/public/agent-faces/model5/text_attrs.json'
import {
  buildAvatarDesc,
  CELL_GRID_COUNT,
  condVector,
  decodeTextModel,
  generateFromLibrary,
  nameKey,
  pickAccentColor,
  readText,
  reject,
  resolve,
  seedKey,
  textBuckets,
} from '../spec'

const spec = condJson as unknown as AutoAvatarSpec
const palette = paletteJson as unknown as AutoAvatarPalette
const textModel = decodeTextModel(textAttrsJson as unknown as AutoAvatarTextModelRaw)
const library = libraryJson as unknown as AutoAvatarLibrary

describe('Agent Faces v5.2 deterministic spec parity', () => {
  it('normalizes names and variant seed keys identically to Python', () => {
    expect(nameKey('  Travel   Consultant \u3000 ')).toBe('travel consultant')
    expect(nameKey('智能客服')).toBe('智能客服')
    expect(seedKey('Bot')).toBe('bot')
    expect(seedKey('Bot', 1)).toBe('bot#1')
    expect(() => seedKey('Bot', -1)).toThrow('variant must be an integer >= 0')
  })

  it('resolves attributes matching Python reference vectors', () => {
    expect(resolve(spec, 'bot')).toEqual({
      eyes: 'dots',
      top: 'twin',
      mode: 'solid',
      body_w: '14',
    })
    expect(resolve(spec, 'travel consultant')).toEqual({
      eyes: 'bar',
      top: 'twin',
      mode: 'frame',
      body_w: '12',
    })
    expect(resolve(spec, '智能客服')).toEqual({
      eyes: 'cyclops',
      top: 'dot',
      mode: 'solid',
      body_w: '12',
    })
    // Frame mode is restricted to bar eyes by the v5.2 grammar.
    expect(resolve(spec, 'bot', { eyes: 'dots', mode: 'frame' }).mode).toBe('solid')

    // Heavy weight forces solid mode (even with bar eyes) and constrains body width to 14/16.
    const heavy = resolve(spec, 'travel consultant', { weight: 'heavy' })
    expect(heavy.eyes).toBe('bar')
    expect(heavy.mode).toBe('solid')
    expect(['14', '16']).toContain(heavy.body_w)

    // Light weight constrains body width to 10/12 without shifting earlier draws.
    const light = resolve(spec, 'bot', { weight: 'light' })
    expect(light.eyes).toBe('dots')
    expect(['10', '12']).toContain(light.body_w)
  })

  it('computes the float32 condition vector bit-identically to Python', () => {
    const cond = condVector(spec, {
      eyes: 'bar',
      top: 'twin',
      mode: 'frame',
      body_w: '12',
    })
    expect(Array.from(cond.slice(0, 8))).toEqual([
      -0.023001492023468018, -0.0033976342529058456, -0.010239440016448498, -0.09530114382505417,
      -0.03930773586034775, -0.02954246662557125, 0.007303965277969837, 0.0419827364385128,
    ])
    const sum = cond.reduce((acc, value) => acc + value, 0)
    expect(sum).toBeCloseTo(0.3326761336065829, 5)
  })

  it('hashes text features and predicts attributes identically for English and Chinese inputs', () => {
    expect(textBuckets(textModel, 'Code Reviewer', '审查 PR，指出 bug 和风格问题')).toEqual([
      598, 625, 707, 824, 1104, 1277, 1418, 1761, 2302, 2641, 2751, 3160, 3982, 4257, 4381, 4769,
      4903, 4939, 5307, 5582, 5753, 5928, 6583, 7230, 7286, 7306, 7327, 7634, 8434, 8504, 8742,
      8822, 10404, 10990, 11107, 11910, 11914, 12276, 12857, 13086, 13164, 13263, 13398, 14022,
      14796, 14860, 15148, 15881, 16305,
    ])
    expect(readText(textModel, 'Code Reviewer', '审查 PR，指出 bug 和风格问题')).toEqual({
      eyes: 'cyclops',
      top: 'i',
      weight: 'heavy',
      temp: 'cool',
    })
    expect(
      readText(textModel, 'Travel Planner', 'Plans trips within your budget and books the hotels'),
    ).toEqual({
      eyes: 'big',
      top: 'hook',
      weight: 'light',
      temp: 'warm',
    })
    expect(
      readText(
        textModel,
        'Test Writer',
        'Generates unit tests for untested functions and opens a PR',
      ),
    ).toEqual({
      eyes: 'cyclops',
      top: 'hook',
      weight: 'unk',
      temp: 'unk',
    })
  })

  it('applies quality rejection checks identically to Python reference grids', () => {
    const toGrid = (s: string) => Uint8Array.from(s, (ch) => Number(ch))
    const passingGrid =
      '0000000000000000000000000033000033000000000000330000330000000000000000000000000000000011000011000000000000110000110000000000001111111100000000000111111111100000000011000000001100000000110111111011000000001101111110110000000011000000001100000000110000000011000000001100000000110000000011111111111100000000111111111111000000000000000000000000000222222222222220000002222222222222200000022222222222222000'
    const accentFaceGrid =
      '0000000000000000000000000000000000000000000000000000000000000000000003300000000000000000033000000000000000000000000000000000011111111110000000000111111111100000000001331111331000000000013311113310000000000100111100100000000001001111001000000000011111111110000000000111111111100000000000000110000000000000222222222222000000022222222222222000000222222222222220000002222222222222200000022222222222222000'
    const smallCutGrid =
      '0000000000000000000000000000000000000000000033011111103300000000330111111033000000000000000000000000000000111111110000000000111111111111000000001011111111010000000011001111001100000000110011110011000000001111111111110000000011111111111100000000011111111110000000000000000000000000000000222222220000000000002222222200000000002222222222220000000022222222222200000022222222222222220000222222222222222200'

    const specksGrid = toGrid(passingGrid)
    specksGrid[0] = 1

    const brokenDotGrid = toGrid(passingGrid)
    const firstAccentCell = brokenDotGrid.indexOf(3)
    brokenDotGrid[firstAccentCell] = 0

    expect(reject(toGrid(passingGrid))).toBeNull()
    expect(reject(toGrid(accentFaceGrid))).toBe('accent_face')
    expect(reject(toGrid(smallCutGrid))).toBe('small_cut')
    expect(reject(specksGrid)).toBe('specks')
    expect(reject(brokenDotGrid)).toBe('broken_dot')
    expect(reject(new Uint8Array(CELL_GRID_COUNT))).toBe('no_face')
  })

  it('selects deterministic accent colors and fallback library faces', () => {
    expect(pickAccentColor(palette, 'travel consultant').accent).toBe('#FE4648')
    expect(pickAccentColor(palette, 'bot#1').accent).toBe('#B498FF')
    expect(pickAccentColor(palette, 'code reviewer', 'cool').accent).toBe('#33B9FA')
    // Opposite-half temperature checks that differ from the unconstrained hash.
    expect(pickAccentColor(palette, 'code reviewer', 'warm').accent).toBe('#FF74BD')
    expect(pickAccentColor(palette, 'travel consultant', 'cool').accent).toBe('#B498FF')

    const lib0 = generateFromLibrary(library, 'Research Agent', 0)
    const lib0Again = generateFromLibrary(library, '  research   agent ', 0)
    const lib1 = generateFromLibrary(library, 'Research Agent', 1)
    expect(lib0.engine).toBe('library')
    expect(lib0.id).toBe(lib0Again.id)
    expect(lib0.grid).toEqual(lib0Again.grid)
    expect(lib1.id).not.toBe(lib0.id)
  })

  it('combines optional role and description cleanly', () => {
    expect(buildAvatarDesc({ role: '  Security Auditor ', description: ' Audits PRs ' })).toBe(
      'Security Auditor Audits PRs',
    )
    expect(buildAvatarDesc({ role: '   ', description: 'Only description' })).toBe(
      'Only description',
    )
    expect(buildAvatarDesc({ role: null, description: '' })).toBe('')
  })
})
