import type * as DrawerModule from '@langgenius/dify-ui/drawer'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  DrawerPopup: {
    cssVariables: [
      {
        name: '--drawer-bleed',
        type: 'length',
        description:
          'Background extension behind the docked edge that covers rubber-band overscroll gaps. Set to `0px` for a floating drawer inset from the viewport edge.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof DrawerModule>
