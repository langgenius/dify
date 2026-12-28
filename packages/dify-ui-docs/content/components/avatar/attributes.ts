import type * as AvatarModule from '@langgenius/dify-ui/avatar'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  Avatar: {
    cssVariables: [
      {
        name: '--avatar-size',
        type: 'length',
        description:
          'The avatar diameter. The `size` prop sets it; override it for a size outside the scale.',
      },
      {
        name: '--avatar-font-size',
        type: 'length',
        description: 'The font size of the fallback initials, set together with `--avatar-size`.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof AvatarModule>
