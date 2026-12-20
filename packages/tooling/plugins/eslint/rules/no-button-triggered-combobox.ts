import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const COMBOBOX_SOURCE = '@langgenius/dify-ui/combobox'
const TRIGGER = 'ComboboxTrigger'
const INPUT_GROUP = 'ComboboxInputGroup'

const rule: TSESLint.RuleModule<'buttonTriggered', []> = {
  meta: {
    type: 'suggestion',
    docs: {
      description:
        'Disallow a @langgenius/dify-ui ComboboxTrigger outside ComboboxInputGroup, the button-triggered combobox that a filterable Select replaces.',
    },
    messages: {
      buttonTriggered:
        'A button that opens a list to pick a value is a filterable Select (`SelectFilterProvider`), not a Combobox with its input in the popup. A list that runs an action is a filterable Menu. See packages/dify-ui-docs/content/guides/selection. A remaining Combobox capability gap disables this rule with the missing capability as the reason.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const localNames = new Map<string, string>()
    const namespaces = new Set<string>()

    function resolve(name: TSESTree.JSXTagNameExpression): string | undefined {
      if (name.type === 'JSXIdentifier') return localNames.get(name.name)
      if (
        name.type === 'JSXMemberExpression' &&
        name.object.type === 'JSXIdentifier' &&
        namespaces.has(name.object.name) &&
        (name.property.name === TRIGGER || name.property.name === INPUT_GROUP)
      )
        return name.property.name
      return undefined
    }

    // Walks up the JSX tree within the enclosing function; a trigger rendered by another component
    // inside the group is not visible here.
    function isInsideInputGroup(node: TSESTree.JSXOpeningElement) {
      for (
        let current: TSESTree.Node | undefined = node.parent.parent;
        current;
        current = current.parent
      ) {
        if (current.type === 'JSXElement' && resolve(current.openingElement.name) === INPUT_GROUP)
          return true
        if (
          current.type === 'ArrowFunctionExpression' ||
          current.type === 'FunctionDeclaration' ||
          current.type === 'FunctionExpression'
        )
          return false
      }
      return false
    }

    return {
      ImportDeclaration(node) {
        if (node.importKind === 'type' || node.source.value !== COMBOBOX_SOURCE) return
        for (const specifier of node.specifiers) {
          if (specifier.type === 'ImportSpecifier') {
            if (specifier.importKind === 'type') continue
            const importedName =
              specifier.imported.type === 'Identifier'
                ? specifier.imported.name
                : specifier.imported.value
            if (importedName === TRIGGER || importedName === INPUT_GROUP)
              localNames.set(specifier.local.name, importedName)
          } else if (specifier.type === 'ImportNamespaceSpecifier') {
            namespaces.add(specifier.local.name)
          }
        }
      },
      JSXOpeningElement(node) {
        if (resolve(node.name) !== TRIGGER || isInsideInputGroup(node)) return
        context.report({ node: node as TSESTree.Node, messageId: 'buttonTriggered' })
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
