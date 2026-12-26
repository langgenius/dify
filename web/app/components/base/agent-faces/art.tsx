import type { AgentFaceEntry } from './faces'
import type { AgentFaceDetail } from './layers'
import { getAgentFaceLayers } from './layers'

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
    >
      <svg
        viewBox={viewBox}
        shapeRendering="geometricPrecision"
        className="block size-full"
        aria-hidden="true"
      >
        <rect x="-4" y="-4" width="28" height="28" className="fill-[#F4F1EA] dark:fill-[#EAE6DC]" />
        {getAgentFaceLayers(face, accent, detail).map(({ d, fill }) => (
          <path key={d} d={d} fill={fill} />
        ))}
      </svg>
    </span>
  )
}
