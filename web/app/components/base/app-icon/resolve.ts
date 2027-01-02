import type { RecommendedAppInfoResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { AgentFaceEntry } from '@/app/components/base/agent-faces/faces'
import type { FacePalettePair } from '@/app/components/base/agent-faces/palette'
import { isAgentFaceIcon, parseAgentFaceIcon } from '@/app/components/base/agent-faces/faces'
import { resolveEmoji } from '@/utils/emoji'

/** An icon as the API stores it. `icon` is a token to resolve, never text to display. */
export type StoredAppIcon = Partial<
  Pick<RecommendedAppInfoResponse, 'icon' | 'icon_type' | 'icon_background' | 'icon_url'>
>

type ResolvedAppIcon =
  | { type: 'image'; src: string | undefined }
  | { type: 'face'; face: AgentFaceEntry; palette?: FacePalettePair }
  | { type: 'emoji'; emoji: string }

/** Decides what a stored icon shows. Returns null when the caller's fallback should show. */
export function resolveAppIcon(icon?: StoredAppIcon | null): ResolvedAppIcon | null {
  if (icon?.icon_type === 'link') return { type: 'image', src: icon.icon || undefined }
  if (icon?.icon_type === 'image') return { type: 'image', src: icon.icon_url || undefined }
  if (!icon?.icon || (icon.icon_type && icon.icon_type !== 'emoji')) return null
  if (isAgentFaceIcon(icon.icon)) {
    const parsed = parseAgentFaceIcon(icon.icon)
    return parsed ? { type: 'face', face: parsed.face, palette: parsed.palette } : null
  }
  return { type: 'emoji', emoji: resolveEmoji(icon.icon) }
}
