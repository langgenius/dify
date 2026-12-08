import type * as DateTimePickerModule from '@langgenius/dify-ui/date-time-picker'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  DateTimePickerGroup: {
    dataAttributes: [
      {
        name: 'data-readonly',
        type: null,
        description: 'Present when the picker is read-only.',
      },
    ],
  },
  DateTimePickerTrigger: {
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
  DateTimePickerContent: {
    internal: [
      {
        name: 'data-option-value',
        reason: 'Internal key used to locate and scroll the active option in the time column.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof DateTimePickerModule>
