import type { CSSProperties } from 'react'
import type { AgentFaceEntry } from './faces'
import { FACE_BG_DARK, FACE_BG_LIGHT, FACE_INK, resolveFacePalette } from './palette'

export type AgentFaceDetail = 'full' | 'compact' | 'tiny'

export type AgentFaceArtProps = {
  face: AgentFaceEntry
  accent?: string | null
  detail?: AgentFaceDetail
  shape?: 'circle' | 'square'
}

/**
 * Pure vector renderer for Dify Agent Faces v5.2 preserving the brand visual grammar:
 * - Warm paper canvas (`#F4F1EA` light / `#EAE6DC` dark)
 * - Klein blue head (`#0033FF`)
 * - Pastel body (`layer`) with `#0033FF` checker-dot halftone at `detail="full"` (≥40px)
 * - Colorful circular dot (`accent`) echoing the dot on Dify's `i`
 *
 * Uses pre-compiled merged `<path>` strings so each avatar renders in ≤5 SVG nodes.
 */
export function AgentFaceArt({
  face,
  accent,
  detail = 'full',
  shape = 'circle',
}: AgentFaceArtProps) {
  const palette = resolveFacePalette(face.defaultPaletteIndex, accent)
  const { geometry } = face
  const viewBox =
    detail === 'tiny'
      ? geometry.tinyViewBox
      : shape === 'circle'
        ? '-1.1 -1.2 22.2 22.2'
        : '0 0 20 20'

  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 block size-full overflow-hidden rounded-[inherit]"
      style={
        {
          '--af-bg': FACE_BG_LIGHT,
          '--af-bg-dark': FACE_BG_DARK,
        } as CSSProperties
      }
    >
      <svg
        viewBox={viewBox}
        shapeRendering="geometricPrecision"
        className="block size-full"
        aria-hidden="true"
      >
        <rect
          x="-4"
          y="-4"
          width="28"
          height="28"
          className="fill-(--af-bg) dark:fill-(--af-bg-dark)"
        />
        {detail !== 'tiny' && geometry.bodyPath && (
          <path d={geometry.bodyPath} fill={palette.layer} />
        )}
        {detail === 'full' && geometry.dotsPath && <path d={geometry.dotsPath} fill={FACE_INK} />}
        <path d={geometry.headPath} fill={FACE_INK} />
        {geometry.accentRectsPath && <path d={geometry.accentRectsPath} fill={palette.accent} />}
        {geometry.accentDots.map(([cx, cy]) => (
          <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r={1} fill={palette.accent} />
        ))}
      </svg>
      <span className="absolute inset-0 rounded-[inherit] ring-1 ring-black/8 ring-inset dark:ring-white/14" />
    </span>
  )
}
