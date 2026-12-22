import type * as TimePickerModule from '@langgenius/dify-ui/time-picker'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  TimePickerGroup: {
    dataAttributes: [
      {
        name: 'data-readonly',
        type: null,
        description: 'Present when the picker is read-only.',
      },
    ],
  },
  TimePickerTrigger: {
    dataAttributes: [
      {
        name: 'data-readonly',
        type: null,
        description: 'Present when the picker is read-only.',
      },
      {
        name: 'data-required',
        type: null,
        description: 'Present when the picker requires a value.',
      },
    ],
  },
  TimePickerContent: {
    internal: [
      {
        name: 'data-option-value',
        reason: 'Internal key used to locate and scroll the active option in the time column.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof TimePickerModule>
