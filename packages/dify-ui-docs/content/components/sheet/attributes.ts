import type * as SheetModule from '@langgenius/dify-ui/sheet'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  SheetContent: {
    internal: [
      {
        name: 'data-side',
        reason: 'Places the sheet and its motion; callers set only the width.',
      },
      {
        name: 'data-modal',
        reason: 'Switches the corner radius; callers set only the width.',
      },
      {
        name: '--sheet-offset',
        reason: 'Distance the sheet travels off its edge while entering and leaving.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof SheetModule>
