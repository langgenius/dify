import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const WRAPPER_TYPES = new Set([
  'TSAsExpression',
  'TSSatisfiesExpression',
  'TSNonNullExpression',
  'TSTypeAssertion',
  'ParenthesizedExpression',
  'ChainExpression',
])

function unwrap(node: TSESTree.Node | undefined): TSESTree.Node | undefined {
  while (
    node &&
    WRAPPER_TYPES.has(node.type) &&
    'expression' in node &&
    typeof node.expression !== 'boolean'
  )
    node = node.expression
  return node
}

function getVariable(sourceCode: TSESLint.SourceCode, node: TSESTree.Identifier) {
  for (
    let scope: TSESLint.Scope.Scope | null = sourceCode.getScope(node);
    scope;
    scope = scope.upper
  ) {
    const variable = scope.set.get(node.name)
    if (variable) return variable
  }
  return undefined
}

function staticPropertyName(node: TSESTree.Node, computed: boolean) {
  if (!computed && node.type === 'Identifier') return node.name
  if (computed && node.type === 'Literal' && typeof node.value === 'string') return node.value
  return undefined
}

function isInvalidateQueriesMember(node: TSESTree.Node | undefined) {
  const target = unwrap(node)
  return (
    target?.type === 'MemberExpression' &&
    staticPropertyName(target.property, target.computed) === 'invalidateQueries'
  )
}

const rule: TSESLint.RuleModule<'preferInvalidateQueryKeys', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Require `invalidateQueryKeys` from `@/service/query-invalidation` instead of calling `.invalidateQueries()` directly in `web/`.',
    },
    schema: [],
    defaultOptions: [],
    messages: {
      preferInvalidateQueryKeys:
        'Use `invalidateQueryKeys(client, [queryKey], options?)` from `@/service/query-invalidation` instead of calling `.invalidateQueries()` directly, so in-flight first loads and unobserved reads are cancelled first.',
    },
  },
  create(context) {
    const invalidateQueriesVariables = new Set<TSESLint.Scope.Variable>()

    return {
      VariableDeclarator(node) {
        if (!node.init) return
        if (node.id.type === 'Identifier' && isInvalidateQueriesMember(node.init)) {
          const variable = getVariable(context.sourceCode, node.id)
          if (variable) invalidateQueriesVariables.add(variable)
          return
        }
        if (node.id.type !== 'ObjectPattern') return
        for (const property of node.id.properties) {
          if (property.type !== 'Property') continue
          if (staticPropertyName(property.key, property.computed) !== 'invalidateQueries') continue
          if (property.value.type !== 'Identifier') continue
          const variable = getVariable(context.sourceCode, property.value)
          if (variable) invalidateQueriesVariables.add(variable)
        }
      },
      CallExpression(node) {
        const callee = unwrap(node.callee)
        if (!callee) return
        if (isInvalidateQueriesMember(callee)) {
          context.report({ node, messageId: 'preferInvalidateQueryKeys' })
          return
        }
        if (callee.type === 'Identifier') {
          const variable = getVariable(context.sourceCode, callee)
          if (variable && invalidateQueriesVariables.has(variable))
            context.report({ node, messageId: 'preferInvalidateQueryKeys' })
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
