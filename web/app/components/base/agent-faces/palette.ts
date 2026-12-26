export const FACE_INK = '#0033FF' as const

export const FACE_PALETTES = [
  {
    accent: '#F37200',
    layer: '#F4B881',
    colorKey: 'iconPicker.color.orange',
  },
  {
    accent: '#E59B00',
    layer: '#EDCA81',
    colorKey: 'iconPicker.color.yellow',
  },
  {
    accent: '#FF74BD',
    layer: '#F9B9D6',
    colorKey: 'iconPicker.color.pink',
  },
  {
    accent: '#FE4648',
    layer: '#F8A4A1',
    colorKey: 'iconPicker.color.red',
  },
  {
    accent: '#41C4AF',
    layer: '#A3DDCF',
    colorKey: 'iconPicker.color.teal',
  },
  {
    accent: '#8CB800',
    layer: '#C5D781',
    colorKey: 'iconPicker.color.green',
  },
  {
    accent: '#33B9FA',
    layer: '#9DD8F1',
    colorKey: 'iconPicker.color.lightBlue',
  },
  {
    accent: '#B498FF',
    layer: '#D7C9F3',
    colorKey: 'iconPicker.color.violet',
  },
] as const

export type FacePalettePair = (typeof FACE_PALETTES)[number]
export type FacePaletteAccent = FacePalettePair['accent']

export function resolveFacePaletteByAccent(accent?: string | null): FacePalettePair | undefined {
  return FACE_PALETTES.find((pair) => pair.accent === accent?.toUpperCase())
}

export function resolveFacePalette(
  defaultPalette: FacePalettePair,
  accentOverride?: string | null,
): FacePalettePair {
  return resolveFacePaletteByAccent(accentOverride) ?? defaultPalette
}
