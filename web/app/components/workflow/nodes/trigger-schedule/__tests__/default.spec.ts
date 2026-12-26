// @vitest-environment node

import type { ScheduleTriggerNodeType } from '../types'
import { withSelectorKey } from '@/test/i18n-mock'
import { BlockEnum } from '../../../types'
import nodeDefault from '../default'

const t = withSelectorKey((key: string) => key)

const createPayload = (
  overrides: Partial<ScheduleTriggerNodeType> = {},
): ScheduleTriggerNodeType => ({
  title: 'Schedule Trigger',
  desc: '',
  type: BlockEnum.TriggerSchedule,
  mode: 'visual',
  frequency: 'daily',
  timezone: 'UTC',
  visual_config: {
    time: '11:30 AM',
  },
  ...overrides,
})

describe('trigger-schedule nodeDefault.checkValid', () => {
  it('accepts valid IANA timezones', () => {
    expect(nodeDefault.checkValid(createPayload({ timezone: 'UTC' }), t)).toEqual({
      isValid: true,
      errorMessage: '',
    })
    expect(nodeDefault.checkValid(createPayload({ timezone: 'America/New_York' }), t)).toEqual({
      isValid: true,
      errorMessage: '',
    })
  })

  it('rejects invalid IANA timezones', () => {
    expect(nodeDefault.checkValid(createPayload({ timezone: 'Invalid/Timezone' }), t)).toEqual({
      isValid: false,
      errorMessage: 'nodes.triggerSchedule.invalidTimezone',
    })
  })
})
