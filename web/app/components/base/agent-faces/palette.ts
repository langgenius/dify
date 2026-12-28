import type { CSSProperties } from 'react'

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
export type FacePaletteAccent = FacePalettePair['accent']
export type FaceSurface = (typeof FACE_SURFACES)[number]
export type FaceSurfaceId = FaceSurface['id']
export type FaceBackgroundToken = FacePaletteAccent | `${FacePaletteAccent}/${FaceSurface['light']}`

const FACE_BACKGROUND_SEPARATOR = '/'
const FACE_BACKGROUND_PATTERN = /^#[\da-f]{6}(?:\/#[\da-f]{6})?$/i

function resolveFacePaletteByAccent(accent?: string | null): FacePalettePair | undefined {
  return FACE_PALETTES.find((pair) => pair.accent === accent?.toUpperCase())
}

function resolveFaceSurface(surface?: string | null): FaceSurface | undefined {
  if (!surface) return undefined
  const upper = surface.toUpperCase()
  return FACE_SURFACES.find((item) => item.id === surface || item.light === upper)
}

/** Whether `value` uses the compound `accent/surface` encoding that is not a plain CSS color. */
export function isCompoundFaceBackground(value: string): boolean {
  return value.includes(FACE_BACKGROUND_SEPARATOR)
}

/** Whether `value` is a syntactically valid Agent Face `icon_background` token. */
export function isAgentFaceBackground(value: string): boolean {
  return FACE_BACKGROUND_PATTERN.test(value)
}

/** CSS custom properties driving light/dark surface fill for an Agent Face surface token. */
export function faceSurfaceVars(surface: FaceSurface): CSSProperties {
  return {
    '--face-surface-light': surface.light,
    '--face-surface-dark': surface.dark,
  } as CSSProperties
}

/**
 * Encodes an Agent Face accent and optional gray surface into the stored `icon_background` string.
 * The default warm gray stays a bare accent hex for full compatibility with existing records.
 */
export function formatFaceBackground(
  accent: FacePaletteAccent,
  surfaceId: FaceSurfaceId = DEFAULT_FACE_SURFACE.id,
): FaceBackgroundToken {
  const surface = resolveFaceSurface(surfaceId) ?? DEFAULT_FACE_SURFACE
  return surface.id === DEFAULT_FACE_SURFACE.id
    ? accent
    : `${accent}${FACE_BACKGROUND_SEPARATOR}${surface.light}`
}

export function parseFaceBackground(background?: string | null): {
  palette?: FacePalettePair
  surface?: FaceSurface
} {
  if (!background) return {}
  const parts = background.trim().split(FACE_BACKGROUND_SEPARATOR)
  if (parts.length > 2) return {}
  const [accentPart, surfacePart] = parts
  return {
    palette: resolveFacePaletteByAccent(accentPart),
    surface: surfacePart ? resolveFaceSurface(surfacePart) : undefined,
  }
}

export function resolveFaceStyle(
  defaultPalette: FacePalettePair,
  background?: string | null,
): { palette: FacePalettePair; surface: FaceSurface } {
  const parsed = parseFaceBackground(background)
  return {
    palette: parsed.palette ?? defaultPalette,
    surface: parsed.surface ?? DEFAULT_FACE_SURFACE,
  }
}
