import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import { staticPropertyName, unwrapExpression as unwrap } from '../utils.ts'

const QUERY_UTILS = new Set(['consoleQuery', 'webAppQuery', 'marketplaceQuery'])
const KEY_FACTORIES = new Set(['key', 'queryKey', 'infiniteKey'])

/** Returns `consoleQuery` for `consoleQuery.apps.get.queryKey(...)`, or `undefined` for other calls. */
function generatedKeyOwner(node: TSESTree.Node) {
  const call = unwrap(node)
  if (call.type !== 'CallExpression') return undefined
  const callee = unwrap(call.callee)
  if (callee.type !== 'MemberExpression') return undefined
  const factory = staticPropertyName(callee.property, callee.computed)
  if (!factory || !KEY_FACTORIES.has(factory)) return undefined
  let object = unwrap(callee.object)
  while (object.type === 'MemberExpression') object = unwrap(object.object)
  return object.type === 'Identifier' && QUERY_UTILS.has(object.name) ? object.name : undefined
}

const rule: TSESLint.RuleModule<'noManualQueryKeyConcat', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow `queryKey` arrays hand-built by spreading a generated query key and appending segments.',
    },
    schema: [],
    defaultOptions: [],
    messages: {
      noManualQueryKeyConcat:
        'Do not hand-concatenate onto a generated `{{owner}}` key. Pass `input` (and `context` for WebApp scopes) to `queryOptions()` / `infiniteOptions()` so the generated key, its `DataTag`, and prefix invalidation stay intact.',
    },
  },
  create(context) {
    return {
      Property(node) {
        if (staticPropertyName(node.key, node.computed) !== 'queryKey') return
        const value = unwrap(node.value)
        // A lone spread only copies the generated key; extra segments are what break the contract.
        if (value.type !== 'ArrayExpression' || value.elements.length < 2) return
        for (const element of value.elements) {
          if (element?.type !== 'SpreadElement') continue
          const owner = generatedKeyOwner(element.argument)
          if (!owner) continue
          context.report({ node: value, messageId: 'noManualQueryKeyConcat', data: { owner } })
          return
        }
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
