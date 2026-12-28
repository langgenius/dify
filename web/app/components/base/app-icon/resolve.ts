import type { RecommendedAppInfoResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { AgentFaceEntry } from '@/app/components/base/agent-faces/faces'
import { getAgentFaceByIcon, isAgentFaceIcon } from '@/app/components/base/agent-faces/faces'
import { isCompoundFaceBackground } from '@/app/components/base/agent-faces/palette'
import { resolveEmoji } from '@/utils/emoji'

/** An icon as the API stores it. `icon` is a token to resolve, never text to display. */
export type StoredAppIcon = Partial<
  Pick<RecommendedAppInfoResponse, 'icon' | 'icon_type' | 'icon_background' | 'icon_url'>
>

type ResolvedAppIcon =
  | { type: 'image'; src: string | undefined }
  | { type: 'face'; face: AgentFaceEntry }
  | { type: 'emoji'; emoji: string; background: string | undefined }

/** Filters out compound Agent Face background tokens that cannot be applied as a plain CSS color. */
export function resolvePlainCssBackground(background?: string | null): string | undefined {
  return background && !isCompoundFaceBackground(background) ? background : undefined
}

/** Decides what a stored icon shows. Returns null when the caller's fallback should show. */
export function resolveAppIcon(icon?: StoredAppIcon | null): ResolvedAppIcon | null {
  if (icon?.icon_type === 'link') return { type: 'image', src: icon.icon || undefined }
  if (icon?.icon_type === 'image') return { type: 'image', src: icon.icon_url || undefined }
  if (!icon?.icon || (icon.icon_type && icon.icon_type !== 'emoji')) return null
  if (isAgentFaceIcon(icon.icon)) {
    const face = getAgentFaceByIcon(icon.icon)
    return face ? { type: 'face', face } : null
  }
  return {
    type: 'emoji',
    emoji: resolveEmoji(icon.icon),
    background: resolvePlainCssBackground(icon.icon_background),
  }
}
