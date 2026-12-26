export const FACE_TEMP_VALUES = ['warm', 'cool'] as const
export type FaceTemp = (typeof FACE_TEMP_VALUES)[number]

export type FacePaletteColorKey =
  | 'iconPicker.color.orange'
  | 'iconPicker.color.yellow'
  | 'iconPicker.color.pink'
  | 'iconPicker.color.red'
  | 'iconPicker.color.teal'
  | 'iconPicker.color.green'
  | 'iconPicker.color.lightBlue'
  | 'iconPicker.color.violet'

type FacePaletteEntryShape = {
  readonly id: string
  readonly accent: `#${string}`
  readonly layer: `#${string}`
  readonly temp: FaceTemp
  readonly colorKey: FacePaletteColorKey
}

export const FACE_BG_LIGHT = '#F4F1EA' as const
export const FACE_BG_DARK = '#EAE6DC' as const
export const FACE_INK = '#0033FF' as const

/**
 * Designer's exact Agent Faces v5.2 palette:
 * 4 warm entries [0..3] followed by 4 cool entries [4..7].
 */
export const FACE_PALETTES = [
  {
    id: 'orange',
    accent: '#F37200',
    layer: '#F4B881',
    temp: 'warm',
    colorKey: 'iconPicker.color.orange',
  },
  {
    id: 'yellow',
    accent: '#E59B00',
    layer: '#EDCA81',
    temp: 'warm',
    colorKey: 'iconPicker.color.yellow',
  },
  {
    id: 'pink',
    accent: '#FF74BD',
    layer: '#F9B9D6',
    temp: 'warm',
    colorKey: 'iconPicker.color.pink',
  },
  {
    id: 'red',
    accent: '#FE4648',
    layer: '#F8A4A1',
    temp: 'warm',
    colorKey: 'iconPicker.color.red',
  },
  {
    id: 'teal',
    accent: '#41C4AF',
    layer: '#A3DDCF',
    temp: 'cool',
    colorKey: 'iconPicker.color.teal',
  },
  {
    id: 'green',
    accent: '#8CB800',
    layer: '#C5D781',
    temp: 'cool',
    colorKey: 'iconPicker.color.green',
  },
  {
    id: 'lightBlue',
    accent: '#33B9FA',
    layer: '#9DD8F1',
    temp: 'cool',
    colorKey: 'iconPicker.color.lightBlue',
  },
  {
    id: 'violet',
    accent: '#B498FF',
    layer: '#D7C9F3',
    temp: 'cool',
    colorKey: 'iconPicker.color.violet',
  },
] as const satisfies readonly FacePaletteEntryShape[]

export type FacePalettePair = (typeof FACE_PALETTES)[number]
export type FacePaletteId = FacePalettePair['id']
export type FacePaletteAccent = FacePalettePair['accent']

const FACE_PALETTE_INDICES = [0, 1, 2, 3, 4, 5, 6, 7] as const
export type FacePaletteIndex = (typeof FACE_PALETTE_INDICES)[number]

export function toFacePaletteIndex(index: number): FacePaletteIndex {
  return FACE_PALETTE_INDICES[index] ?? 0
}

export function isFaceTemp(value: string): value is FaceTemp {
  return value === 'warm' || value === 'cool'
}

const paletteByAccent: ReadonlyMap<string, FacePalettePair> = new Map(
  FACE_PALETTES.map((pair) => [pair.accent.toUpperCase(), pair] as const),
)

export function resolveFacePaletteByAccent(accent?: string | null): FacePalettePair | undefined {
  if (!accent) return undefined
  return paletteByAccent.get(accent.toUpperCase())
}

export function resolveFacePalette(
  defaultPaletteIndex: FacePaletteIndex,
  accentOverride?: string | null,
): FacePalettePair {
  return resolveFacePaletteByAccent(accentOverride) ?? FACE_PALETTES[defaultPaletteIndex]
}
