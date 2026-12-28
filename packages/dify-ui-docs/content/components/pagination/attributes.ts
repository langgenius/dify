import type * as PaginationModule from '@langgenius/dify-ui/pagination'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  PaginationPageJump: {
    internal: [
      {
        name: 'data-page-summary',
        reason:
          'Reserves the width of the page summary text through a CSS `attr()` pseudo-element.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof PaginationModule>
