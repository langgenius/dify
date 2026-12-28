import type * as ToastModule from '@langgenius/dify-ui/toast'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

const stacking = 'Stacking geometry derived from the Base UI toast variables on each card.'

export const attributes = {
  Toaster: {
    internal: [
      {
        name: 'data-side',
        reason:
          'Anchors the viewport and cards to the top or bottom edge and mirrors their motion.',
      },
      ...[
        '--toast-current-height',
        '--toast-direction',
        '--toast-expanded-offset-y',
        '--toast-gap',
        '--toast-peek',
        '--toast-scale',
        '--toast-shrink',
      ].map((name) => ({ name, reason: stacking })),
    ],
  },
} satisfies DifyOwnedAttributes<typeof ToastModule>
