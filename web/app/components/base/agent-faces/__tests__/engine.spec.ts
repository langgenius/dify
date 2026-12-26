import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaces, parseAgentFaceId } from '../faces'
import { FACE_PALETTES, resolveFacePalette } from '../palette'
import {
  extractUsedAgentFaceIds,
  getCuratedAgentFaces,
  pickAntiCollisionAgentFace,
} from '../selection'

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

describe('agent-faces anti-collision selection', () => {
  it('skips faces that are already used', () => {
    expect(pickAntiCollisionAgentFace({ random: () => 0 }).face.id).toBe('f000')
    expect(pickAntiCollisionAgentFace({ usedFaceIds: ['f000'], random: () => 0 }).face.id).toBe(
      'f001',
    )
  })

  it('avoids the current eyes and recent accents', () => {
    const picked = pickAntiCollisionAgentFace({
      recentAccents: ['#F37200', '#E59B00'],
      currentId: 'f000',
      currentEyes: 'cyclops',
      currentAccent: '#FF74BD',
      random: () => 0,
    })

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
