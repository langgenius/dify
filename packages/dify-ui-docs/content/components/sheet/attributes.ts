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
      {
        name: '--sheet-direction',
        reason: 'Sign of the edge the sheet leaves through, for its motion.',
      },
      {
        name: 'data-stacked',
        reason: 'Steps the sheet back while another sheet is stacked on top of it.',
      },
      {
        name: 'data-resizing',
        reason:
          'Animates the width from when a sheet is stacked on top until this one is back to its own.',
      },
      {
        name: '--sheet-frontmost-width',
        reason: 'Width of the frontmost sheet, which the sheets behind it take on.',
      },
      {
        name: '--sheet-step',
        reason: 'Distance a sheet steps back per sheet on top, limited by the free viewport width.',
      },
      {
        name: '--sheet-depth',
        reason: 'Number of sheets stacked on top, for the distance a sheet steps back.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof SheetModule>
