// @vitest-environment node

import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { callIcon } from '../agent-call-presentation'

function iconFor(targetIcon: ConsoleCallLogDetail['target_icon']) {
  const call = {
    call_id: 'call-1',
    target_kind: 'dify',
    target_id: 'agent',
    target_icon: targetIcon,
    created_at: '2026-12-10T06:00:00Z',
    reply_state: 'pending',
    status: 'running',
    status_details: { lifecycle_status: 'running' },
  } as const
  return callIcon(call satisfies ConsoleCallLogDetail)
}

it('uses a signed upload URL and never treats the file identifier as a URL', () => {
  const url = '/files/asset/file-preview?timestamp=123&sign=abc'
  expect(iconFor({ icon_type: 'image', icon: 'asset', icon_url: url })).toEqual({
    icon_type: 'image',
    icon_url: url,
  })
  expect(iconFor({ icon_type: 'image', icon: 'asset' })?.icon_url).toBeUndefined()
})

it('keeps HTTPS link icons and falls back for missing or invalid links', () => {
  const url = 'https://assets.example/child.png'
  expect(iconFor({ icon_type: 'link', icon: url })?.icon).toBe(url)
  expect(iconFor({ icon_type: 'link', icon: 'javascript:void(0)' })?.icon).toBeUndefined()
  expect(iconFor(null)).toBeUndefined()
})
