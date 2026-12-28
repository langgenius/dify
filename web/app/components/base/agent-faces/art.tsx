import type { AgentFaceEntry } from './faces'
import type { AgentFaceDetail } from './layers'
import type { FacePalettePair } from './palette'
import { resolveAgentFaceRender } from './layers'
import { faceSurfaceVars } from './palette'

type AgentFaceArtProps = {
  face: AgentFaceEntry
  palette?: FacePalettePair
  /** Stored `icon_background` hex (gray paper surface, or legacy accent hex). */
  background?: string | null
  detail?: AgentFaceDetail
  shape?: 'circle' | 'square'
}

/** Draws a face over its whole parent, which supplies the size and corner radius. */
export function AgentFaceArt({
  face,
  palette,
  background,
  detail = 'full',
  shape = 'circle',
}: AgentFaceArtProps) {
  const { geometry } = face
  const { surface, layers } = resolveAgentFaceRender(face, detail, { palette, background })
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
      style={faceSurfaceVars(surface)}
    >
      <svg viewBox={viewBox} shapeRendering="geometricPrecision" className="block size-full">
        <rect
          x="-4"
          y="-4"
          width="28"
          height="28"
          className="fill-(--face-surface-light) dark:fill-(--face-surface-dark)"
        />
        {layers.map(({ d, fill }) => (
          <path key={d} d={d} fill={fill} />
        ))}
      </svg>
    </span>
  )
}
