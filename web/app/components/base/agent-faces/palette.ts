type FacePaletteColorKey =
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
  readonly colorKey: FacePaletteColorKey
}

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
    colorKey: 'iconPicker.color.orange',
  },
  {
    id: 'yellow',
    accent: '#E59B00',
    layer: '#EDCA81',
    colorKey: 'iconPicker.color.yellow',
  },
  {
    id: 'pink',
    accent: '#FF74BD',
    layer: '#F9B9D6',
    colorKey: 'iconPicker.color.pink',
  },
  {
    id: 'red',
    accent: '#FE4648',
    layer: '#F8A4A1',
    colorKey: 'iconPicker.color.red',
  },
  {
    id: 'teal',
    accent: '#41C4AF',
    layer: '#A3DDCF',
    colorKey: 'iconPicker.color.teal',
  },
  {
    id: 'green',
    accent: '#8CB800',
    layer: '#C5D781',
    colorKey: 'iconPicker.color.green',
  },
  {
    id: 'lightBlue',
    accent: '#33B9FA',
    layer: '#9DD8F1',
    colorKey: 'iconPicker.color.lightBlue',
  },
  {
    id: 'violet',
    accent: '#B498FF',
    layer: '#D7C9F3',
    colorKey: 'iconPicker.color.violet',
  },
] as const satisfies readonly FacePaletteEntryShape[]

export type FacePalettePair = (typeof FACE_PALETTES)[number]
export type FacePaletteAccent = FacePalettePair['accent']

const FACE_PALETTE_INDICES = [0, 1, 2, 3, 4, 5, 6, 7] as const
export type FacePaletteIndex = (typeof FACE_PALETTE_INDICES)[number]

export function toFacePaletteIndex(index: number): FacePaletteIndex {
  return FACE_PALETTE_INDICES[index] ?? 0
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
