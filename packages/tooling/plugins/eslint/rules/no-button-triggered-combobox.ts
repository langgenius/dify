import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import { createComponentImportTracker } from './component-imports.ts'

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
    const imports = createComponentImportTracker(
      new Map([['@langgenius/dify-ui/combobox', new Set([TRIGGER, INPUT_GROUP])]]),
    )

    // Stops at the enclosing function, so a trigger rendered by another component inside the
    // group is reported.
    function isInsideInputGroup(node: TSESTree.JSXOpeningElement) {
      for (
        let current: TSESTree.Node | undefined = node.parent.parent;
        current;
        current = current.parent
      ) {
        if (
          current.type === 'JSXElement' &&
          imports.resolve(current.openingElement.name) === INPUT_GROUP
        )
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
      ImportDeclaration: imports.ImportDeclaration,
      JSXOpeningElement(node) {
        if (imports.resolve(node.name) !== TRIGGER || isInsideInputGroup(node)) return
        context.report({ node: node as TSESTree.Node, messageId: 'buttonTriggered' })
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
