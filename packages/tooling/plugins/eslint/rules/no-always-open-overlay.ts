import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const OVERLAY_ROOTS = new Map<string, ReadonlySet<string>>([
  ['@langgenius/dify-ui/alert-dialog', new Set(['AlertDialog'])],
  ['@langgenius/dify-ui/autocomplete', new Set(['Autocomplete'])],
  ['@langgenius/dify-ui/combobox', new Set(['Combobox'])],
  ['@langgenius/dify-ui/context-menu', new Set(['ContextMenu', 'ContextMenuSubmenu'])],
  ['@langgenius/dify-ui/date-picker', new Set(['DatePicker'])],
  ['@langgenius/dify-ui/date-time-picker', new Set(['DateTimePicker'])],
  ['@langgenius/dify-ui/dialog', new Set(['Dialog'])],
  ['@langgenius/dify-ui/drawer', new Set(['Drawer'])],
  ['@langgenius/dify-ui/infotip', new Set(['Infotip'])],
  ['@langgenius/dify-ui/menu', new Set(['Menu', 'MenuSubmenu'])],
  ['@langgenius/dify-ui/popover', new Set(['Popover'])],
  ['@langgenius/dify-ui/preview-card', new Set(['PreviewCard'])],
  ['@langgenius/dify-ui/select', new Set(['Select'])],
  ['@langgenius/dify-ui/sheet', new Set(['Sheet'])],
  ['@langgenius/dify-ui/time-picker', new Set(['TimePicker'])],
  ['@langgenius/dify-ui/tooltip', new Set(['Tooltip'])],
])

// `Autocomplete` and `Combobox` render an inline listbox (not a floating popup) when `inline` is set.
const INLINE_CAPABLE_ROOTS = new Set(['Autocomplete', 'Combobox'])

function getAttribute(openingElement: TSESTree.JSXOpeningElement, attributeName: string) {
  return openingElement.attributes.find(
    (attribute): attribute is TSESTree.JSXAttribute =>
      attribute.type === 'JSXAttribute' &&
      attribute.name.type === 'JSXIdentifier' &&
      attribute.name.name === attributeName,
  )
}

function isTrueBooleanAttribute(attribute: TSESTree.JSXAttribute | undefined) {
  if (!attribute) return false
  if (attribute.value === null) return true
  if (attribute.value.type !== 'JSXExpressionContainer') return false
  const { expression } = attribute.value
  return expression.type === 'Literal' && expression.value === true
}

const rule: TSESLint.RuleModule<'alwaysOpenOverlay', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow rendering @langgenius/dify-ui overlay roots unconditionally open (`open` or `open={true}`).',
    },
    messages: {
      alwaysOpenOverlay:
        'Do not render <{{component}}> unconditionally open (`open` / `open={true}`). Conditionally mounting an always-open overlay root bypasses its close transition, focus restoration, and dismissal lifecycle. Keep <{{component}}> mounted and control it with `open={isOpen}`, a Trigger, or a shared handle.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const rootNames = new Map<string, string>()
    const namespaceNames = new Map<string, ReadonlySet<string>>()

    return {
      ImportDeclaration(node) {
        if (node.importKind === 'type') return
        const components = OVERLAY_ROOTS.get(node.source.value)
        if (!components) return

        for (const specifier of node.specifiers) {
          if (specifier.type === 'ImportSpecifier') {
            if (specifier.importKind === 'type') continue
            const importedName =
              specifier.imported.type === 'Identifier'
                ? specifier.imported.name
                : specifier.imported.value
            if (components.has(importedName)) rootNames.set(specifier.local.name, importedName)
          } else if (specifier.type === 'ImportNamespaceSpecifier') {
            namespaceNames.set(specifier.local.name, components)
          }
        }
      },
      JSXOpeningElement(node) {
        let component: string | undefined
        if (node.name.type === 'JSXIdentifier') {
          component = rootNames.get(node.name.name)
        } else if (
          node.name.type === 'JSXMemberExpression' &&
          node.name.object.type === 'JSXIdentifier' &&
          node.name.property.type === 'JSXIdentifier'
        ) {
          const components = namespaceNames.get(node.name.object.name)
          if (components?.has(node.name.property.name)) component = node.name.property.name
        }
        if (!component) return

        if (
          INLINE_CAPABLE_ROOTS.has(component) &&
          isTrueBooleanAttribute(getAttribute(node, 'inline'))
        )
          return

        const openAttribute = getAttribute(node, 'open')
        if (!openAttribute || !isTrueBooleanAttribute(openAttribute)) return

        context.report({
          node: openAttribute,
          messageId: 'alwaysOpenOverlay',
          data: { component },
        })
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
