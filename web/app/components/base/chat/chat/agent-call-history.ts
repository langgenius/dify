import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { zCallLogExchange, zCallTargetIcon } from '@dify/contracts/api/console/agent/zod.gen'
import { z } from 'zod'
import { isActiveCall } from '@/app/components/base/chat/call-status'

// Keep URL restrictions at the untrusted history boundary.
const targetIcon = zCallTargetIcon
  .extend({
    icon_background: z
      .string()
      .regex(/^#[\da-f]{6}$/i)
      .nullish(),
  })
  .refine(({ icon_type, icon, icon_url }) => {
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

// Only restore public exchange fields. Invalid optional metadata should
// never discard the task, answer or lifecycle of an otherwise valid call.
const fields = zCallLogExchange.shape
const historyCall = zCallLogExchange.extend({
  target_name: fields.target_name.catch(undefined),
  target_icon: targetIcon.nullish().catch(undefined),
  status_message: fields.status_message.catch(undefined),
  input_gap: fields.input_gap.catch(undefined),
  task_name: fields.task_name.catch(undefined),
  task_title: fields.task_title.catch(undefined),
  messages: fields.messages.catch(undefined),
  previous_call_id: fields.previous_call_id.catch(undefined),
  context_id: fields.context_id.catch(undefined),
  last_sequence: fields.last_sequence.catch(0),
  next_sequence: fields.next_sequence.catch(0),
  has_more: fields.has_more.catch(false),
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
  return isActiveCall(lifecycle)
}

// This is a display fallback only. The recorded lifecycle and stop evidence remain untouched.
export function stoppedAgentCalls(calls: ConsoleCallLogDetail[] | undefined) {
  return calls?.map((call) =>
    isPendingAgentCall(call) ? { ...call, status: 'stop_unconfirmed' as const } : call,
  )
}
