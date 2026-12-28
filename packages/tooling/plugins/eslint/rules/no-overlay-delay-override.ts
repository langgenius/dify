import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import { createComponentImportTracker } from './component-imports.ts'

const DELAY_OWNERS = new Map<string, ReadonlySet<string>>([
  ['@langgenius/dify-ui/context-menu', new Set(['ContextMenuSubmenuTrigger'])],
  ['@langgenius/dify-ui/infotip', new Set(['InfotipTrigger'])],
  ['@langgenius/dify-ui/menu', new Set(['MenuTrigger', 'MenuSubmenuTrigger'])],
  ['@langgenius/dify-ui/popover', new Set(['PopoverTrigger'])],
  ['@langgenius/dify-ui/tooltip', new Set(['TooltipProvider', 'TooltipTrigger'])],
])

const DELAY_ATTRIBUTES = new Set(['delay', 'closeDelay'])

const rule: TSESLint.RuleModule<'delayOverride', []> = {
  meta: {
    type: 'suggestion',
    docs: {
      description:
        'Disallow `delay` and `closeDelay` on @langgenius/dify-ui tooltip, popover, infotip and menu parts.',
    },
    messages: {
      delayOverride:
        'Do not set `{{attribute}}` on <{{component}}>. Hover timing comes from Base UI and dify-ui defaults, which also keep nested overlays closing in order. A dense list that needs faster hover timing disables this rule with the reason.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const imports = createComponentImportTracker(DELAY_OWNERS)

    return {
      ImportDeclaration: imports.ImportDeclaration,
      JSXOpeningElement(node) {
        const component = imports.resolve(node.name)
        if (!component) return

        for (const attribute of node.attributes) {
          if (
            attribute.type !== 'JSXAttribute' ||
            attribute.name.type !== 'JSXIdentifier' ||
            !DELAY_ATTRIBUTES.has(attribute.name.name)
          )
            continue
          context.report({
            node: attribute as TSESTree.Node,
            messageId: 'delayOverride',
            data: { attribute: attribute.name.name, component },
          })
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
