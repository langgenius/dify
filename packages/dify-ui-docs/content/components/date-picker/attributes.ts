import type * as DatePickerModule from '@langgenius/dify-ui/date-picker'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  DatePickerGroup: {
    dataAttributes: [
      {
        name: 'data-readonly',
        type: null,
        description: 'Present when the picker is read-only.',
      },
    ],
  },
  DatePickerTrigger: {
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
  DatePickerContent: {
    internal: [
      {
        name: 'data-option-value',
        reason:
          'Internal key used to locate and scroll the active option in the month and year selector.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof DatePickerModule>
