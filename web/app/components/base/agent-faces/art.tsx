import type { CSSProperties } from 'react'
import type { AgentFaceEntry } from './faces'
import type { AgentFaceDetail } from './layers'
import { getAgentFaceLayers } from './layers'
import { resolveFaceStyle } from './palette'

type AgentFaceArtProps = {
  face: AgentFaceEntry
  /** Stored `icon_background` token (bare accent hex or `accent/surfaceLight`). */
  background?: string | null
  detail?: AgentFaceDetail
  shape?: 'circle' | 'square'
}

/** Draws a face over its whole parent, which supplies the size and corner radius. */
export function AgentFaceArt({
  face,
  background,
  detail = 'full',
  shape = 'circle',
}: AgentFaceArtProps) {
  const { geometry } = face
  const { surface } = resolveFaceStyle(face.defaultPalette, background)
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
          '--face-surface-light': surface.light,
          '--face-surface-dark': surface.dark,
        } as CSSProperties
      }
    >
      <svg viewBox={viewBox} shapeRendering="geometricPrecision" className="block size-full">
        <rect
          x="-4"
          y="-4"
          width="28"
          height="28"
          className="fill-(--face-surface-light) dark:fill-(--face-surface-dark)"
        />
        {getAgentFaceLayers(face, background, detail).map(({ d, fill }) => (
          <path key={d} d={d} fill={fill} />
        ))}
      </svg>
    </span>
  )
}
