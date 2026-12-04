import type * as ContextMenuModule from '@langgenius/dify-ui/context-menu'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

const variant = {
  name: 'data-variant',
  type: "'default' | 'destructive'",
  description: 'The item variant, set by the `variant` prop.',
}

export const attributes = {
  ContextMenuItem: { dataAttributes: [variant] },
  ContextMenuLinkItem: { dataAttributes: [variant] },
  ContextMenuSubmenuTrigger: { dataAttributes: [variant] },
} satisfies DifyOwnedAttributes<typeof ContextMenuModule>
