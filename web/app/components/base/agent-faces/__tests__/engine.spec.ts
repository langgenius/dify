import type { AgentFaceClassifierModel } from '../classifier'
import { loadAgentFaceClassifier, readAgentFaceText } from '../classifier'
import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaces, parseAgentFaceId } from '../faces'
import { FACE_PALETTES, resolveFacePalette } from '../palette'
import {
  extractUsedAgentFaceIds,
  getCuratedAgentFaces,
  pickAntiCollisionAgentFace,
} from '../selection'
import { matchAgentFaceCandidates, matchAgentFaceForText } from '../semantic-match'

describe('agent-faces packed dataset and geometry', () => {
  it('reconstructs all 300 faces with compiled SVG paths and valid metadata', () => {
    const allFaces = getAgentFaces()
    const curatedFaces = getCuratedAgentFaces()
    expect(allFaces).toHaveLength(300)
    expect(curatedFaces).toHaveLength(20)

    for (const face of allFaces) {
      expect(face.geometry.headPath.length).toBeGreaterThan(0)
      expect(face.geometry.tinyViewBox.split(' ')).toHaveLength(4)
      expect(getAgentFaceByIcon(formatAgentFaceIcon(face.id))).toBe(face)
    }

    expect(parseAgentFaceId('face:f000')).toBe('f000')
    expect(parseAgentFaceId('face:missing')).toBeUndefined()
    expect(parseAgentFaceId('🤖')).toBeUndefined()
  })

  it('resolves custom accent overrides and falls back to the face default palette', () => {
    const face = getAgentFaces()[0]!
    expect(resolveFacePalette(face.defaultPaletteIndex, '#f37200').id).toBe('orange')
    expect(resolveFacePalette(face.defaultPaletteIndex, '#unknown')).toBe(
      FACE_PALETTES[face.defaultPaletteIndex],
    )
  })
})

describe('agent-faces semantic text readout', () => {
  let classifier: AgentFaceClassifierModel

  beforeAll(async () => {
    classifier = await loadAgentFaceClassifier()
  })

  it.each([
    {
      name: 'Deep Research',
      desc: 'Reads hundreds of sources and writes a careful, cited report',
      expected: { eyes: 'cyclops', top: 'i' },
    },
    {
      name: 'Bug Hunter',
      desc: 'Watches the logs overnight and flags anything unusual',
      expected: { eyes: 'bar' },
    },
    {
      name: 'Study Buddy',
      desc: 'A friendly tutor that explains maths step by step',
      expected: { eyes: 'dots', top: 'i', temp: 'warm' },
    },
    {
      name: 'Data Analyst',
      desc: 'Turns spreadsheets into charts and plain answers',
      expected: { eyes: 'bar', top: 'none', temp: 'cool' },
    },
    {
      name: '合同审阅员',
      desc: '标出合同里的风险条款，并给出修改建议。',
      expected: { eyes: 'tall', top: 'i' },
    },
    {
      name: '翻译润色',
      desc: '翻译中英日三语内容，保持术语和语气一致。',
      expected: { eyes: 'cyclops', top: 'none', temp: 'cool' },
    },
  ])('matches designer readout for $name', ({ name, desc, expected }) => {
    const readout = readAgentFaceText(classifier, name, desc)
    for (const [key, value] of Object.entries(expected)) {
      expect(readout[key as keyof typeof readout]).toBe(value)
    }
  })

  it('matches library faces with predicted traits and warm/cool palette bands', () => {
    const warm = matchAgentFaceForText(classifier, {
      name: 'Study Buddy',
      description: 'A friendly tutor that explains maths step by step',
      variant: 0,
    })
    expect(warm.face.attrs.eyes).toBe('dots')
    expect(warm.face.attrs.top).toBe('i')
    expect(warm.palette.temp).toBe('warm')

    const cool = matchAgentFaceForText(classifier, {
      name: 'Data Analyst',
      description: 'Turns spreadsheets into charts and plain answers',
      variant: 0,
    })
    expect(cool.face.attrs.eyes).toBe('bar')
    expect(cool.face.attrs.top).toBe('none')
    expect(cool.palette.temp).toBe('cool')

    const variant0 = matchAgentFaceForText(classifier, { name: 'Study Buddy', variant: 0 })
    const variant1 = matchAgentFaceForText(classifier, { name: 'Study Buddy', variant: 1 })
    expect(`${variant1.face.id}:${variant1.palette.accent}`).not.toBe(
      `${variant0.face.id}:${variant0.palette.accent}`,
    )

    const candidates = matchAgentFaceCandidates(
      classifier,
      {
        name: 'Study Buddy',
        description: 'A friendly tutor that explains maths step by step',
      },
      4,
    )
    expect(candidates).toHaveLength(4)
    expect(new Set(candidates.map((c) => c.face.id)).size).toBe(4)
    for (const candidate of candidates) {
      expect(candidate.palette.temp).toBe('warm')
    }
  })
})

describe('agent-faces anti-collision selection', () => {
  it('avoids workspace used faces, current eyes, and recent accents', () => {
    const used = getAgentFaces()
      .slice(0, 10)
      .map((f) => f.id)
    const picked = pickAntiCollisionAgentFace({
      usedFaceIds: used,
      recentAccents: ['#F37200', '#E59B00'],
      currentId: 'f000',
      currentEyes: 'cyclops',
      currentAccent: '#FF74BD',
      random: () => 0,
    })

    expect(used).not.toContain(picked.face.id)
    expect(picked.face.attrs.eyes).not.toBe('cyclops')
    expect(['#F37200', '#E59B00', '#FF74BD']).not.toContain(picked.palette.accent)
  })

  it('extracts face IDs and up to three valid palette accents from agent icons', () => {
    const { usedFaceIds, recentAccents } = extractUsedAgentFaceIds([
      { icon: 'face:f000', icon_background: '#F37200' },
      { icon: '🧸', icon_background: '#F5F3FF' },
      { icon: 'face:f001', icon_background: '#not-a-palette' },
      { icon: 'face:f002', icon_background: '#41C4AF' },
      { icon: 'face:f003', icon_background: '#33B9FA' },
      { icon: 'face:f004', icon_background: '#B498FF' },
    ])

    expect(usedFaceIds).toEqual(['f000', 'f001', 'f002', 'f003', 'f004'])
    expect(recentAccents).toEqual(['#F37200', '#41C4AF', '#33B9FA'])
  })
})
