import type * as SheetModule from '@langgenius/dify-ui/sheet'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  SheetContent: {
    dataAttributes: [
      {
        name: 'data-side',
        type: "'start' | 'end'",
        description: 'The edge of the viewport the sheet docks to.',
      },
      {
        name: 'data-modal',
        type: null,
        description: 'Present when the sheet is modal.',
      },
    ],
    internal: [
      {
        name: '--sheet-offset',
        reason: 'Distance the sheet travels off its edge while entering and leaving.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof SheetModule>
