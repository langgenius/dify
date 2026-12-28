import { describe, expect, it } from 'vite-plus/test'
import { zAgentLogDeletionPreviewPayload } from './generated/api/console/agent/zod.gen.ts'
import {
  zAppLogDeletionPreviewPayload,
  zLogDeletionCreatePayload,
  zLogDeletionPreviewResponse,
} from './generated/api/console/apps/zod.gen.ts'

const users = { account_ids: [], end_user_ids: [] }
const period = { start: '2025-01-01T00:00:00Z', end: '2025-02-01T00:00:00Z' }

describe('Console deletion contracts', () => {
  it('rejects unsupported filters instead of stripping them before preview', () => {
    const chat = { ...users, ...period, log_kind: 'conversation', annotation_status: 'all' }
    const agent = { ...users, ...period, log_kind: 'agent' }
    const workflow = {
      ...users,
      log_kind: 'workflow',
      created_at__after: period.start,
      created_at__before: period.end,
      status: null,
    }
    expect(zAppLogDeletionPreviewPayload.parse({ filters: chat })).toEqual({ filters: chat })
    expect(zAppLogDeletionPreviewPayload.parse({ filters: workflow })).toEqual({
      filters: workflow,
    })
    expect(zAgentLogDeletionPreviewPayload.parse({ filters: agent })).toEqual({ filters: agent })
    expect(
      zAppLogDeletionPreviewPayload.safeParse({ filters: { ...chat, keyword: 'test' } }).success,
    ).toBe(false)
    expect(
      zAgentLogDeletionPreviewPayload.safeParse({ filters: { ...agent, sources: ['webapp'] } })
        .success,
    ).toBe(false)
    expect(
      zAppLogDeletionPreviewPayload.safeParse({ filters: { ...workflow, status: 'paused' } })
        .success,
    ).toBe(false)
  })

  it('requires a preview ID and accepts no replacement filters on submission', () => {
    const timeout = { target_name: 'Support', log_count: null, row_count: null, preview_id: null }
    expect(zLogDeletionPreviewResponse.parse(timeout)).toEqual(timeout)
    const payload = { confirmation_name: 'Support', preview_id: timeout.preview_id }
    expect(zLogDeletionCreatePayload.safeParse(payload).success).toBe(false)
    const confirmed = { ...payload, preview_id: 'a4115890-bb99-49a4-a81d-4d369032f647' }
    expect(zLogDeletionCreatePayload.parse(confirmed)).toEqual(confirmed)
    expect(zLogDeletionCreatePayload.safeParse({ ...confirmed, filters: users }).success).toBe(
      false,
    )
  })
})
