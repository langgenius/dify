export type FaceTemp = 'warm' | 'cool'

export type FacePalettePair = {
  id: string
  accent: string
  layer: string
  temp: FaceTemp
  colorKey:
    | 'iconPicker.color.orange'
    | 'iconPicker.color.yellow'
    | 'iconPicker.color.pink'
    | 'iconPicker.color.red'
    | 'iconPicker.color.teal'
    | 'iconPicker.color.green'
    | 'iconPicker.color.lightBlue'
    | 'iconPicker.color.violet'
}

export const FACE_BG_LIGHT = '#F4F1EA'
export const FACE_BG_DARK = '#EAE6DC'
export const FACE_INK = '#0033FF'

/**
 * Designer's exact Agent Faces v5.2 palette:
 * 4 warm entries [0..3] followed by 4 cool entries [4..7].
 */
export const FACE_PALETTES: readonly FacePalettePair[] = [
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
] as const

const paletteByAccent = new Map(
  FACE_PALETTES.map((pair) => [pair.accent.toUpperCase(), pair] as const),
)

export function resolveFacePalette(
  defaultPaletteIndex: number,
  accentOverride?: string | null,
): FacePalettePair {
  if (accentOverride) {
    const matched = paletteByAccent.get(accentOverride.toUpperCase())
    if (matched) return matched
  }
  return FACE_PALETTES[defaultPaletteIndex] ?? FACE_PALETTES[0]!
}
