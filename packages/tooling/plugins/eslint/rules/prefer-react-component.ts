import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

type FunctionNode =
  | TSESTree.ArrowFunctionExpression
  | TSESTree.FunctionDeclaration
  | TSESTree.FunctionExpression

type FunctionFrame = {
  hasJsx: boolean
  node: FunctionNode
  parent: FunctionFrame | undefined
  returns: TSESTree.ReturnStatement[]
}

function isJsxOrNullExpression(node: TSESTree.Node | null | undefined): boolean {
  if (!node) return false

  if (node.type === 'JSXElement' || node.type === 'JSXFragment') return true
  if (node.type === 'Literal') return node.value === null
  if (node.type === 'LogicalExpression') {
    return node.operator === '&&' && isJsxOrNullExpression(node.right)
  }
  if (node.type === 'ArrayExpression') {
    return node.elements.length > 0 && node.elements.every(isJsxOrNullExpression)
  }
  if (node.type === 'ConditionalExpression') {
    return isJsxOrNullExpression(node.consequent) && isJsxOrNullExpression(node.alternate)
  }
  if (
    node.type === 'TSAsExpression' ||
    node.type === 'TSNonNullExpression' ||
    node.type === 'TSSatisfiesExpression' ||
    node.type === 'TSTypeAssertion'
  ) {
    return isJsxOrNullExpression(node.expression)
  }
  return false
}

function getFunctionName(node: FunctionNode): string | null {
  if (node.id?.type === 'Identifier') return node.id.name

  let parent: TSESTree.Node | undefined = node.parent
  while (parent?.type === 'CallExpression') parent = parent.parent

  if (parent?.type === 'VariableDeclarator' && parent.id.type === 'Identifier')
    return parent.id.name

  return null
}

function isUseCallbackCall(node: TSESTree.Node | undefined): node is TSESTree.CallExpression {
  if (node?.type !== 'CallExpression') return false

  const { callee } = node
  if (callee.type === 'Identifier') return callee.name === 'useCallback'

  return (
    callee.type === 'MemberExpression' &&
    !callee.computed &&
    callee.property.type === 'Identifier' &&
    callee.property.name === 'useCallback'
  )
}

function getBinding(node: FunctionNode): TSESTree.Identifier | null {
  if (node.type === 'FunctionDeclaration') return node.id

  // `useCallback(fn, deps)` returns `fn`, so the wrapped helper is bound to the hook result.
  let parent: TSESTree.Node | undefined = node.parent
  if (isUseCallbackCall(parent) && parent.arguments[0] === node) parent = parent.parent

  return parent?.type === 'VariableDeclarator' && parent.id.type === 'Identifier' ? parent.id : null
}

function isReactScope(frame: FunctionFrame): boolean {
  return frame.hasJsx || /^(?:[A-Z]|use[A-Z])/.test(getFunctionName(frame.node) ?? '')
}

function isNestedInReactScope(frame: FunctionFrame): boolean {
  let parent = frame.parent
  while (parent) {
    if (isReactScope(parent)) return true
    parent = parent.parent
  }
  return false
}

function returnsOnlyJsxOrNull({ node, returns }: FunctionFrame): boolean {
  if (node.async || node.generator) return false

  if (node.body.type !== 'BlockStatement') return isJsxOrNullExpression(node.body)

  return (
    returns.length > 0 && returns.every((statement) => isJsxOrNullExpression(statement.argument))
  )
}

const rule: TSESLint.RuleModule<'useComponent', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow JSX- or null-returning helper functions directly invoked inside React components or hooks. Extract a React component instead.',
    },
    messages: {
      useComponent:
        'Use a React component instead of "{{name}}". Functions that return JSX or null and are directly invoked inside React components or hooks should be extracted as components.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const stack: FunctionFrame[] = []
    const candidates: { binding: TSESTree.Identifier; frame: FunctionFrame }[] = []

    function isDirectlyInvoked(binding: TSESTree.Identifier): boolean {
      const parent = binding.parent
      if (!parent) return false
      const variable = context.sourceCode
        .getDeclaredVariables(parent)
        .find((entry) => entry.name === binding.name)
      if (!variable) return false

      return variable.references.some((reference) => {
        const refParent = reference.identifier.parent
        return refParent?.type === 'CallExpression' && refParent.callee === reference.identifier
      })
    }

    function enterFunction(node: FunctionNode) {
      stack.push({ node, parent: stack.at(-1), hasJsx: false, returns: [] })
    }

    function exitFunction(node: FunctionNode) {
      const frame = stack.pop()
      const binding = getBinding(node)

      if (
        !frame?.parent ||
        !binding ||
        !returnsOnlyJsxOrNull(frame) ||
        !isDirectlyInvoked(binding)
      ) {
        return
      }

      candidates.push({ binding, frame })
    }

    return {
      ArrowFunctionExpression: enterFunction,
      FunctionDeclaration: enterFunction,
      FunctionExpression: enterFunction,
      'ArrowFunctionExpression:exit': exitFunction,
      'FunctionDeclaration:exit': exitFunction,
      'FunctionExpression:exit': exitFunction,
      ReturnStatement(node) {
        stack.at(-1)?.returns.push(node)
      },
      JSXElement() {
        const frame = stack.at(-1)
        if (frame) frame.hasJsx = true
      },
      JSXFragment() {
        const frame = stack.at(-1)
        if (frame) frame.hasJsx = true
      },
      'Program:exit': function () {
        // Parent JSX may appear after the nested helper, so check once traversal finishes.
        for (const { binding, frame } of candidates) {
          if (isNestedInReactScope(frame)) {
            context.report({
              node: binding,
              messageId: 'useComponent',
              data: { name: binding.name },
            })
          }
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
