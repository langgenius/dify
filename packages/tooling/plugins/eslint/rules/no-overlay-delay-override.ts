import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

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
    const componentNames = new Map<string, string>()
    const namespaceNames = new Map<string, ReadonlySet<string>>()

    return {
      ImportDeclaration(node) {
        if (node.importKind === 'type') return
        const components = DELAY_OWNERS.get(node.source.value)
        if (!components) return

        for (const specifier of node.specifiers) {
          if (specifier.type === 'ImportSpecifier') {
            if (specifier.importKind === 'type') continue
            const importedName =
              specifier.imported.type === 'Identifier'
                ? specifier.imported.name
                : specifier.imported.value
            if (components.has(importedName)) componentNames.set(specifier.local.name, importedName)
          } else if (specifier.type === 'ImportNamespaceSpecifier') {
            namespaceNames.set(specifier.local.name, components)
          }
        }
      },
      JSXOpeningElement(node) {
        let component: string | undefined
        if (node.name.type === 'JSXIdentifier') {
          component = componentNames.get(node.name.name)
        } else if (
          node.name.type === 'JSXMemberExpression' &&
          node.name.object.type === 'JSXIdentifier' &&
          node.name.property.type === 'JSXIdentifier'
        ) {
          const components = namespaceNames.get(node.name.object.name)
          if (components?.has(node.name.property.name)) component = node.name.property.name
        }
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
