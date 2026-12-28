import type { CSSProperties } from 'react'

export const FACE_INK = '#0033FF' as const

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
] as const

/**
 * Five OKLCH equal-lightness low-chroma gray paper surfaces (Light L≈95.9%, Dark L≈92.5%)
 * calibrated to match the baseline warm paper (#F4F1EA / #EAE6DC) and harmonize with all
 * eight body/accent palettes and Klein Blue (#0033FF).
 */
export const FACE_SURFACES = [
  {
    id: 'warmGray',
    light: '#F4F1EA',
    dark: '#EAE6DC',
    labelKey: 'iconPicker.agentFace.surface.warmGray',
  },
  {
    id: 'neutralGray',
    light: '#F1F1F1',
    dark: '#E6E6E6',
    labelKey: 'iconPicker.agentFace.surface.neutralGray',
  },
  {
    id: 'coolGray',
    light: '#ECF2F9',
    dark: '#E0E7F0',
    labelKey: 'iconPicker.agentFace.surface.coolGray',
  },
  {
    id: 'warmGreenGray',
    light: '#F0F3E9',
    dark: '#E5E8DC',
    labelKey: 'iconPicker.agentFace.surface.warmGreenGray',
  },
  {
    id: 'coolGreenGray',
    light: '#E9F4F1',
    dark: '#DCEAE6',
    labelKey: 'iconPicker.agentFace.surface.coolGreenGray',
  },
] as const

export const DEFAULT_FACE_SURFACE = FACE_SURFACES[0]

export type FacePalettePair = (typeof FACE_PALETTES)[number]
export type FacePaletteId = FacePalettePair['id']
export type FacePaletteAccent = FacePalettePair['accent']
export type FaceSurface = (typeof FACE_SURFACES)[number]
export type FaceSurfaceId = FaceSurface['id']
export type FaceSurfaceHex = FaceSurface['light']

export function resolveFacePalette(palette?: string | null): FacePalettePair | undefined {
  if (!palette) return undefined
  const upper = palette.toUpperCase()
  return FACE_PALETTES.find((pair) => pair.id === palette || pair.accent === upper)
}

export function resolveFaceSurface(surface?: string | null): FaceSurface | undefined {
  if (!surface) return undefined
  const upper = surface.toUpperCase()
  return FACE_SURFACES.find((item) => item.id === surface || item.light === upper)
}

/** CSS custom properties driving light/dark surface fill for an Agent Face surface token. */
export function faceSurfaceVars(surface: FaceSurface): CSSProperties {
  return {
    '--face-surface-light': surface.light,
    '--face-surface-dark': surface.dark,
  } as CSSProperties
}

/**
 * Encodes an Agent Face gray paper surface as a plain 6-digit CSS hex string for `icon_background`.
 */
export function formatFaceSurfaceBackground(
  surfaceId: FaceSurfaceId = DEFAULT_FACE_SURFACE.id,
): FaceSurfaceHex {
  return (resolveFaceSurface(surfaceId) ?? DEFAULT_FACE_SURFACE).light
}

/**
 * Resolves the foreground palette and gray paper surface for an Agent Face.
 * Accent overrides come from the `face:<id>:<color>` token; legacy PR #49616 records that stored
 * an accent hex in `icon_background` remain readable because accent and surface hex sets are disjoint.
 */
export function resolveFaceStyle(
  defaultPalette: FacePalettePair,
  paletteOverride?: FacePalettePair,
  background?: string | null,
): { palette: FacePalettePair; surface: FaceSurface } {
  const surface = resolveFaceSurface(background)
  const legacyPalette = !paletteOverride && !surface ? resolveFacePalette(background) : undefined
  return {
    palette: paletteOverride ?? legacyPalette ?? defaultPalette,
    surface: surface ?? DEFAULT_FACE_SURFACE,
  }
}
