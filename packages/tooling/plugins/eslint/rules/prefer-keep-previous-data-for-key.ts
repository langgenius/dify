import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import { staticPropertyName, unwrapExpression as unwrap } from '../utils.ts'

const OPTIONS_FACTORIES = new Set(['queryOptions', 'infiniteOptions'])
// Generated path params are snake_case: `app_id`, `dataset_id`, or a bare `id`.
const ENTITY_ID_KEY = /(?:^|_)id$/u

function findProperty(object: TSESTree.ObjectExpression, name: string) {
  for (const property of object.properties) {
    if (
      property.type === 'Property' &&
      staticPropertyName(property.key, property.computed) === name
    )
      return property
  }
  return undefined
}

function getVariable(sourceCode: TSESLint.SourceCode, node: TSESTree.Identifier) {
  let scope: TSESLint.Scope.Scope | null = sourceCode.getScope(node)
  while (scope && !scope.set.has(node.name)) scope = scope.upper
  return scope?.set.get(node.name)
}

/** Returns the initializer of the `const` an identifier is lexically bound to, if it has one. */
function constInitializer(sourceCode: TSESLint.SourceCode, node: TSESTree.Identifier) {
  const definitions = getVariable(sourceCode, node)?.defs
  const definition = definitions?.length === 1 ? definitions[0] : undefined
  if (definition?.type !== 'Variable') return undefined
  const declarator = definition.node
  if (declarator.id.type !== 'Identifier' || !declarator.init) return undefined
  const declaration = declarator.parent
  return declaration.type === 'VariableDeclaration' && declaration.kind === 'const'
    ? declarator.init
    : undefined
}

const MAX_RESOLUTION_DEPTH = 8

/**
 * Resolves the object literals an expression can evaluate to, through branches, callbacks, and
 * local `const` bindings. `seen` and the depth limit stop self-referential initializers.
 */
function objectCandidates(
  sourceCode: TSESLint.SourceCode,
  node: TSESTree.Node,
  depth = 0,
  seen = new Set<TSESTree.Node>(),
): TSESTree.ObjectExpression[] {
  const target = unwrap(node)
  if (depth > MAX_RESOLUTION_DEPTH || seen.has(target)) return []
  seen.add(target)
  const next = (child: TSESTree.Node) => objectCandidates(sourceCode, child, depth + 1, seen)
  if (target.type === 'ObjectExpression') return [target]
  if (target.type === 'Identifier') {
    // `const input = { params: { app_id: appId } }; queryOptions({ input })`
    const init = constInitializer(sourceCode, target)
    return init ? next(init) : []
  }
  if (target.type === 'ConditionalExpression')
    return [...next(target.consequent), ...next(target.alternate)]
  if (target.type === 'LogicalExpression') return [...next(target.left), ...next(target.right)]
  if (target.type !== 'ArrowFunctionExpression' && target.type !== 'FunctionExpression') return []
  // `infiniteOptions({ input: (pageParam) => ({ params, query }) })`
  if (target.body.type !== 'BlockStatement') return next(target.body)
  return target.body.body.flatMap((statement) =>
    statement.type === 'ReturnStatement' && statement.argument ? next(statement.argument) : [],
  )
}

/** Returns the entity ID path param (`app_id`, `id`) that `options.input` scopes the query to. */
function entityParam(sourceCode: TSESLint.SourceCode, options: TSESTree.ObjectExpression) {
  const input = findProperty(options, 'input')
  if (!input) return undefined
  for (const candidate of objectCandidates(sourceCode, input.value)) {
    const params = findProperty(candidate, 'params')
    if (!params) continue
    for (const paramsObject of objectCandidates(sourceCode, params.value)) {
      for (const property of paramsObject.properties) {
        if (property.type !== 'Property') continue
        const name = staticPropertyName(property.key, property.computed)
        if (name !== undefined && ENTITY_ID_KEY.test(name)) return name
      }
    }
  }
  return undefined
}

function optionsFactoryArgument(node: TSESTree.Node) {
  const call = unwrap(node)
  if (call.type !== 'CallExpression') return undefined
  const callee = unwrap(call.callee)
  if (callee.type !== 'MemberExpression') return undefined
  const name = staticPropertyName(callee.property, callee.computed)
  if (!name || !OPTIONS_FACTORIES.has(name)) return undefined
  const argument = call.arguments[0] && unwrap(call.arguments[0])
  return argument?.type === 'ObjectExpression' ? argument : undefined
}

/** Whether `node` is bound, in its own lexical scope, to TanStack Query's `keepPreviousData` import. */
function isTanStackKeepPreviousData(sourceCode: TSESLint.SourceCode, node: TSESTree.Identifier) {
  const definition = getVariable(sourceCode, node)?.defs[0]
  if (definition?.type !== 'ImportBinding') return false
  const specifier = definition.node
  const declaration = definition.parent
  return (
    declaration.type === 'ImportDeclaration' &&
    declaration.source.value === '@tanstack/react-query' &&
    specifier.type === 'ImportSpecifier' &&
    staticPropertyName(specifier.imported, false) === 'keepPreviousData'
  )
}

function usesKeepPreviousData(sourceCode: TSESLint.SourceCode, node: TSESTree.Node): boolean {
  const target = unwrap(node)
  if (target.type === 'Identifier') return isTanStackKeepPreviousData(sourceCode, target)
  if (target.type === 'ConditionalExpression')
    return (
      usesKeepPreviousData(sourceCode, target.consequent) ||
      usesKeepPreviousData(sourceCode, target.alternate)
    )
  if (target.type === 'LogicalExpression')
    return (
      usesKeepPreviousData(sourceCode, target.left) ||
      usesKeepPreviousData(sourceCode, target.right)
    )
  return false
}

const rule: TSESLint.RuleModule<'preferKeepPreviousDataForKey', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Require `keepPreviousDataForKey` instead of bare `keepPreviousData` on entity-scoped queries.',
    },
    schema: [],
    defaultOptions: [],
    messages: {
      preferKeepPreviousDataForKey:
        'This query is scoped to an entity by `params.{{param}}`, so bare `keepPreviousData` shows the previous entity’s rows after a switch. Use `keepPreviousDataForKey(<entity key prefix>)` from `@/service/query-placeholder`.',
    },
  },
  create(context) {
    /** Options objects whose `input` decides the entity: the literal itself plus spread factories. */
    function relatedOptions(object: TSESTree.ObjectExpression) {
      const related = [object]
      for (const property of object.properties) {
        if (property.type !== 'SpreadElement') continue
        let argument = unwrap(property.argument)
        if (argument.type === 'Identifier') {
          const definition = getVariable(context.sourceCode, argument)?.defs[0]
          const init =
            definition?.node.type === 'VariableDeclarator' ? definition.node.init : undefined
          if (!init) continue
          argument = unwrap(init)
        }
        const spreadOptions = optionsFactoryArgument(argument)
        if (spreadOptions) related.push(spreadOptions)
      }
      return related
    }

    return {
      Property(node) {
        if (staticPropertyName(node.key, node.computed) !== 'placeholderData') return
        if (node.parent.type !== 'ObjectExpression') return
        if (!usesKeepPreviousData(context.sourceCode, node.value)) return
        for (const options of relatedOptions(node.parent)) {
          const param = entityParam(context.sourceCode, options)
          if (!param) continue
          context.report({
            node: node.value,
            messageId: 'preferKeepPreviousDataForKey',
            data: { param },
          })
          return
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
