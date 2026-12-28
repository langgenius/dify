import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import {
  zCallLogSummary,
  zConsoleCallLogDetail,
  zIconType,
} from '@dify/contracts/api/console/agent/zod.gen'
import { z } from 'zod'
import { isAgentFaceIcon } from '@/app/components/base/agent-faces/faces'
import { isAgentFaceBackground } from '@/app/components/base/agent-faces/palette'

const hexColorPattern = /^#[\da-f]{6}$/i

const targetIcon = z
  .object({
    icon_type: zIconType,
    icon: z.string().nullish(),
    icon_background: z.string().nullish(),
    icon_url: z.string().nullish(),
  })
  .refine(({ icon_type, icon, icon_background, icon_url }) => {
    if (icon_background != null) {
      const validBackground =
        icon_type === 'emoji' && isAgentFaceIcon(icon)
          ? isAgentFaceBackground(icon_background)
          : hexColorPattern.test(icon_background)
      if (!validBackground) return false
    }
    if (icon_type === 'emoji') return !!icon && !icon_url
    if (icon_type === 'image' ? icon : icon_url) return false
    // Uploaded images use signed file URLs. Linked icons must be retained HTTPS paths.
    const src = icon_type === 'image' ? icon_url : icon
    if (!src || /[\s\p{Cc}\\]/u.test(src)) return false
    if (icon_type === 'link' && (src.length > 2048 || /\[redacted\]/i.test(src))) return false
    if (icon_type === 'image' && /^\/(?!\/)/.test(src)) return true
    if (!/^https?:\/\//i.test(src) || !URL.canParse(src)) return false
    const url = new URL(src)
    if (url.username || url.password) return false
    return icon_type === 'image' || (url.protocol === 'https:' && !url.search && !url.hash)
  })

// History returns public exchanges, without the extra access granted by a Console log.
// Validate newer display fields independently so malformed metadata cannot hide a valid call.
const historyCall = zCallLogSummary.extend({
  ...zConsoleCallLogDetail.pick({
    input: true,
    output: true,
    messages: true,
    next_sequence: true,
    has_more: true,
  }).shape,
  status_message: z.string().optional().catch(undefined),
  target_name: z.string().optional().catch(undefined),
  target_icon: targetIcon.optional().catch(undefined),
  input_gap: z
    .object({
      reason: z.enum([
        'parent_input_timeout',
        'parent_input_unavailable',
        'parent_input_unconfirmed',
      ]),
      completed_work: z.string(),
      missing_input: z.string(),
      artifacts: z.array(z.json()),
    })
    .optional()
    .catch(undefined),
})

export function readHistoryAgentCalls(message: unknown) {
  if (!message || typeof message !== 'object' || !('agent_calls' in message)) return []
  if (!Array.isArray(message.agent_calls)) return []
  return message.agent_calls.flatMap((value: unknown) => {
    const result = historyCall.safeParse(value)
    if (!result.success) return []
    const { target_name, target_icon, input_gap, status_message, ...call } = result.data
    const hasTarget = call.target_kind === 'dify' && call.status !== 'not_executed'
    // Only trust the server's per-call projection. Business output may contain identical JSON.
    const hasGap =
      call.target_kind !== 'external' && call.status_details.lifecycle_status === 'succeeded'
    return [
      {
        ...call,
        ...(hasTarget && target_name && { target_name }),
        ...(hasTarget && target_icon && { target_icon }),
        ...(hasGap && input_gap && { input_gap }),
        ...(status_message && { status_message }),
      },
    ]
  })
}

export function isPendingAgentCall(call: ConsoleCallLogDetail) {
  const lifecycle = call.status_details.lifecycle_status
  return lifecycle === 'queued' || lifecycle === 'dispatching' || lifecycle === 'running'
}

// This is a display fallback only. The recorded lifecycle and stop evidence remain untouched.
export function stoppedAgentCalls(calls: ConsoleCallLogDetail[] | undefined) {
  return calls?.map((call) =>
    isPendingAgentCall(call) ? { ...call, status: 'stop_unconfirmed' as const } : call,
  )
}
