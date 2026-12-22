import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const TANSTACK_REACT_QUERY = '@tanstack/react-query'
const QUERY_HOOKS = new Set([
  'useQuery',
  'useSuspenseQuery',
  'useInfiniteQuery',
  'useSuspenseInfiniteQuery',
  'useMutation',
])
const CACHE_METHODS = new Set(['getQueryData', 'setQueryData'])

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

function staticPropertyName(member: TSESTree.MemberExpression) {
  if (!member.computed && member.property.type === 'Identifier') return member.property.name
  if (
    member.computed &&
    member.property.type === 'Literal' &&
    typeof member.property.value === 'string'
  )
    return member.property.value
  return undefined
}

function importedTanstackHookName(
  sourceCode: TSESLint.SourceCode,
  callee: TSESTree.Node | undefined,
): string | undefined {
  const target = unwrap(callee)
  if (!target) return undefined

  if (target.type === 'Identifier') {
    const definition = getVariable(sourceCode, target)?.defs[0]
    if (
      definition?.type !== 'ImportBinding' ||
      definition.parent.type !== 'ImportDeclaration' ||
      definition.parent.source.value !== TANSTACK_REACT_QUERY ||
      definition.node.type !== 'ImportSpecifier'
    )
      return undefined
    const importedName =
      definition.node.imported.type === 'Identifier'
        ? definition.node.imported.name
        : definition.node.imported.value
    return QUERY_HOOKS.has(importedName) ? importedName : undefined
  }

  if (target.type === 'MemberExpression') {
    const propertyName = staticPropertyName(target)
    if (!propertyName || !QUERY_HOOKS.has(propertyName)) return undefined
    const object = unwrap(target.object)
    if (object?.type !== 'Identifier') return undefined
    const definition = getVariable(sourceCode, object)?.defs[0]
    if (
      definition?.type !== 'ImportBinding' ||
      definition.parent.type !== 'ImportDeclaration' ||
      definition.parent.source.value !== TANSTACK_REACT_QUERY ||
      definition.node.type !== 'ImportNamespaceSpecifier'
    )
      return undefined
    return propertyName
  }

  return undefined
}

function cacheMethodName(callee: TSESTree.Node | undefined): string | undefined {
  const target = unwrap(callee)
  if (target?.type !== 'MemberExpression') return undefined
  const propertyName = staticPropertyName(target)
  return propertyName && CACHE_METHODS.has(propertyName) ? propertyName : undefined
}

const rule: TSESLint.RuleModule<'noHookTypeArguments' | 'noCacheMethodTypeArguments', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow explicit type arguments on TanStack Query hooks and DataTag-typed cache methods.',
    },
    schema: [],
    defaultOptions: [],
    messages: {
      noHookTypeArguments:
        'Do not pass explicit type arguments to `{{name}}`. Let `queryOptions`/`mutationOptions` or `queryFn`/`mutationFn` infer the types instead.',
      noCacheMethodTypeArguments:
        'Do not pass explicit type arguments to `{{name}}`. Pass a tagged key from `consoleQuery`, `webAppQuery`, or `queryOptions()` so the data type is inferred from its `DataTag`.',
    },
  },
  create(context) {
    const hasHookImport = context.sourceCode.ast.body.some(
      (statement) =>
        statement.type === 'ImportDeclaration' && statement.source.value === TANSTACK_REACT_QUERY,
    )

    return {
      CallExpression(node) {
        const typeArguments = node.typeArguments
        if (!typeArguments || !typeArguments.params.length) return

        const cacheMethod = cacheMethodName(node.callee)
        if (cacheMethod) {
          context.report({
            node: typeArguments,
            messageId: 'noCacheMethodTypeArguments',
            data: { name: cacheMethod },
          })
          return
        }

        if (!hasHookImport) return
        const hookName = importedTanstackHookName(context.sourceCode, node.callee)
        if (hookName) {
          context.report({
            node: typeArguments,
            messageId: 'noHookTypeArguments',
            data: { name: hookName },
          })
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
