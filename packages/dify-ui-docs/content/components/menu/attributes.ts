import type * as MenuModule from '@langgenius/dify-ui/menu'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

const variant = {
  name: 'data-variant',
  type: "'default' | 'destructive'",
  description: 'The item variant, set by the `variant` prop.',
}

export const attributes = {
  MenuItem: { dataAttributes: [variant] },
  MenuLinkItem: { dataAttributes: [variant] },
  MenuSubmenuTrigger: { dataAttributes: [variant] },
} satisfies DifyOwnedAttributes<typeof MenuModule>
