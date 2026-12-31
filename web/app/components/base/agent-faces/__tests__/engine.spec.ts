import {
  formatAgentFaceIcon,
  getAgentFaceByIcon,
  getAgentFaces,
  parseAgentFaceIcon,
} from '../faces'
import { renderAgentFaceSvg } from '../layers'
import {
  DEFAULT_FACE_SURFACE,
  FACE_PALETTES,
  FACE_SURFACES,
  formatFaceSurfaceBackground,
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

    expect(parseAgentFaceIcon('face:f000')?.face.id).toBe('f000')
    expect(parseAgentFaceIcon('face:f000:teal')).toMatchObject({
      face: { id: 'f000' },
      palette: { id: 'teal', accent: '#41C4AF' },
    })
    expect(parseAgentFaceIcon('face:f000:futureColor')).toMatchObject({
      face: { id: 'f000' },
      palette: undefined,
    })
    expect(parseAgentFaceIcon('face:f000:')).toBeUndefined()
    expect(parseAgentFaceIcon('face:f000:teal:extra')).toBeUndefined()
    expect(parseAgentFaceIcon('face:missing')).toBeUndefined()
    expect(parseAgentFaceIcon('🤖')).toBeUndefined()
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

  it('encodes foreground color in icon and keeps icon_background a plain 6-digit surface hex', () => {
    const face = getAgentFaces()[0]!
    const nonDefaultPalette = FACE_PALETTES.find((p) => p.id !== face.defaultPalette.id)!

    // Default palette omits the `:color` suffix; non-default palettes append `:color`.
    expect(formatAgentFaceIcon(face.id, face.defaultPalette.id)).toBe(`face:${face.id}`)
    expect(formatAgentFaceIcon(face.id, nonDefaultPalette.id)).toBe(
      `face:${face.id}:${nonDefaultPalette.id}`,
    )

    // Every gray paper surface encodes as a standard 6-digit CSS hex string.
    for (const surface of FACE_SURFACES) {
      expect(formatFaceSurfaceBackground(surface.id)).toMatch(/^#[0-9A-F]{6}$/)
    }
    expect(formatFaceSurfaceBackground('warmGray')).toBe('#F4F1EA')
    expect(formatFaceSurfaceBackground('coolGray')).toBe('#ECF2F9')

    const parsed = parseAgentFaceIcon(`face:${face.id}:teal`)!
    expect(resolveFaceStyle(face.defaultPalette, parsed.palette, '#ecf2f9')).toMatchObject({
      palette: { id: 'teal', accent: '#41C4AF' },
      surface: { id: 'coolGray', light: '#ECF2F9', dark: '#E0E7F0' },
    })

    // Legacy dev records storing an accent hex in icon_background remain readable.
    expect(resolveFaceStyle(face.defaultPalette, undefined, '#f37200')).toMatchObject({
      palette: { id: 'orange', accent: '#F37200' },
      surface: DEFAULT_FACE_SURFACE,
    })

    // Unknown background falls back cleanly to default warm gray without losing foreground palette.
    expect(resolveFaceStyle(face.defaultPalette, parsed.palette, '#unknown')).toMatchObject({
      palette: { id: 'teal', accent: '#41C4AF' },
      surface: DEFAULT_FACE_SURFACE,
    })

    expect(renderAgentFaceSvg(face, { background: '#F4F1EA' })).toContain('fill="#F4F1EA"')
    const customSvg = renderAgentFaceSvg(face, {
      palette: parsed.palette,
      background: '#E9F4F1',
    })
    expect(customSvg).toContain('fill="#E9F4F1"')
    expect(customSvg).toContain('fill="#41C4AF"')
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
    expect(picked.paletteId).toBe('pink')
    expect(picked.accent).toBe('#FF74BD')
    expect(picked.surfaceId).toBe(FACE_SURFACES[1].id)
    expect(picked.icon).toBe(formatAgentFaceIcon(picked.face.id, 'pink'))
    expect(picked.background).toBe('#F1F1F1')
  })

  it('still picks another face when every face is used', () => {
    const [current, next] = getAgentFaces()
    const usedFaceIds = getAgentFaces().map((face) => face.id)
    expect(pickAntiCollisionAgentFace({ usedFaceIds, current }).face).toBe(next)
  })

  it('extracts face IDs and up to three rendered accents from colored and legacy records', () => {
    const f001DefaultAccent = getAgentFaces()[1]!.defaultPalette.accent
    const { usedFaceIds, avoidAccents } = extractUsedAgentFaceIds([
      { icon: 'face:f000', icon_background: '#F37200' },
      { icon: '🧸', icon_background: '#F5F3FF' },
      { icon: 'face:f001', icon_background: '#F4F1EA' },
      { icon: 'face:f002:teal', icon_background: '#ECF2F9' },
      { icon: 'face:f003:lightBlue', icon_background: '#E9F4F1' },
    ])

    expect(usedFaceIds).toEqual(['f000', 'f001', 'f002', 'f003'])
    expect(avoidAccents).toEqual(['#F37200', f001DefaultAccent, '#41C4AF'])
  })
})
