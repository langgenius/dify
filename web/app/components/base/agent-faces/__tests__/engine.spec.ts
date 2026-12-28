import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaces, parseAgentFaceId } from '../faces'
import { renderAgentFaceSvg } from '../layers'
import {
  DEFAULT_FACE_SURFACE,
  FACE_SURFACES,
  formatFaceBackground,
  parseFaceBackground,
  resolveFaceStyle,
} from '../palette'
import {
  extractUsedAgentFaceIds,
  getCuratedAgentFaces,
  pickAntiCollisionAgentFace,
} from '../selection'

describe('agent-faces packed dataset and geometry', () => {
  it('reconstructs all 300 faces with compiled SVG paths', () => {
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

  it.each([
    { id: 'face:f000', eyes: 'cyclops', top: 'i', viewBox: '0.5 0 19 19' },
    { id: 'face:f150', eyes: 'tall', top: 'i', viewBox: '2 0 16 16' },
    { id: 'face:f299', eyes: 'dots', top: 'hook', viewBox: '3 0.5 14 14' },
  ])('keeps the stored ID $id on the same face', ({ id, eyes, top, viewBox }) => {
    const face = getAgentFaceByIcon(id)!
    expect(face.attrs).toEqual({ eyes, top })
    expect(face.geometry.tinyViewBox).toBe(viewBox)
  })

  it('resolves custom accent and gray surface tokens with backward-compatible fallbacks', () => {
    const face = getAgentFaces()[0]!
    expect(resolveFaceStyle(face.defaultPalette, '#f37200').palette.accent).toBe('#F37200')
    expect(resolveFaceStyle(face.defaultPalette, '#unknown').palette).toBe(face.defaultPalette)

    // Default warm gray stays bare hex for compatibility with existing stored records.
    expect(formatFaceBackground('#F37200', 'warmGray')).toBe('#F37200')
    expect(formatFaceBackground('#F37200', 'coolGray')).toBe('#F37200/#ECF2F9')

    expect(resolveFaceStyle(face.defaultPalette, '#f37200/#ecf2f9')).toMatchObject({
      palette: { accent: '#F37200' },
      surface: { id: 'coolGray', light: '#ECF2F9', dark: '#E0E7F0' },
    })
    expect(resolveFaceStyle(face.defaultPalette, '#F37200/coolGreenGray')).toMatchObject({
      palette: { accent: '#F37200' },
      surface: { id: 'coolGreenGray', light: '#E9F4F1' },
    })
    expect(resolveFaceStyle(face.defaultPalette, '#F37200/#unknown')).toMatchObject({
      palette: { accent: '#F37200' },
      surface: DEFAULT_FACE_SURFACE,
    })
    expect(parseFaceBackground('#F37200/#ECF2F9/extra')).toEqual({})

    expect(renderAgentFaceSvg(face, '#F37200')).toContain('fill="#F4F1EA"')
    expect(renderAgentFaceSvg(face, '#F37200/#E9F4F1')).toContain('fill="#E9F4F1"')
  })
})

describe('agent-faces anti-collision selection', () => {
  beforeEach(() => {
    const random = vi.spyOn(Math, 'random').mockReturnValue(0)
    onTestFinished(() => random.mockRestore())
  })

  it('skips faces that are already used', () => {
    expect(pickAntiCollisionAgentFace().face.id).toBe('f000')
    expect(pickAntiCollisionAgentFace({ usedFaceIds: ['f000'] }).face.id).toBe('f001')
  })

  it('avoids the current eyes, accents, and gray surfaces', () => {
    const current = getAgentFaces()[0]!
    const picked = pickAntiCollisionAgentFace({
      avoidAccents: ['#F37200', '#E59B00'],
      avoidSurfaceIds: ['warmGray'],
      current,
    })

    expect(picked.face.attrs.eyes).not.toBe(current.attrs.eyes)
    expect(picked.accent).toBe('#FF74BD')
    expect(picked.surfaceId).toBe(FACE_SURFACES[1].id)
    expect(picked.background).toBe('#FF74BD/#F1F1F1')
  })

  it('still picks another face when every face is used', () => {
    const [current, next] = getAgentFaces()
    const usedFaceIds = getAgentFaces().map((face) => face.id)
    expect(pickAntiCollisionAgentFace({ usedFaceIds, current }).face).toBe(next)
  })

  it('extracts face IDs and up to three valid palette accents from bare and compound icon backgrounds', () => {
    const { usedFaceIds, avoidAccents } = extractUsedAgentFaceIds([
      { icon: 'face:f000', icon_background: '#F37200' },
      { icon: '🧸', icon_background: '#F5F3FF' },
      { icon: 'face:f001', icon_background: '#not-a-palette' },
      { icon: 'face:f002', icon_background: '#41C4AF/#ECF2F9' },
      { icon: 'face:f003', icon_background: '#33B9FA/#E9F4F1' },
      { icon: 'face:f004', icon_background: '#B498FF' },
    ])

    expect(usedFaceIds).toEqual(['f000', 'f001', 'f002', 'f003', 'f004'])
    expect(avoidAccents).toEqual(['#F37200', '#41C4AF', '#33B9FA'])
  })
})
