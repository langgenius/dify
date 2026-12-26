import type { AgentFaceEntry } from './faces'
import type { AgentFaceDetail } from './layers'
import { getAgentFaceLayers } from './layers'

type AgentFaceArtProps = {
  face: AgentFaceEntry
  accent?: string | null
  detail?: AgentFaceDetail
  shape?: 'circle' | 'square'
}

/** Draws a face over its whole parent, which supplies the size and corner radius. */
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
      <svg viewBox={viewBox} shapeRendering="geometricPrecision" className="block size-full">
        <rect x="-4" y="-4" width="28" height="28" className="fill-[#F4F1EA] dark:fill-[#EAE6DC]" />
        {getAgentFaceLayers(face, accent, detail).map(({ d, fill }) => (
          <path key={d} d={d} fill={fill} />
        ))}
      </svg>
    </span>
  )
}
