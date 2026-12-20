import type { Rule } from 'eslint'

type Node = Rule.Node

const CALLBACKS = new Set(['onMutate', 'onSuccess', 'onError', 'onSettled'])

const WRITE_METHODS = new Set(['post', 'put', 'patch', 'delete'])
// `consoleQuery.*.mutationOptions()` and project helpers that wrap it, such as
// `logoutMutationOptions()`. TanStack's bare `mutationOptions()` identity helper carries no policy.
const MUTATION_OPTIONS_HELPER = /MutationOptions$/u

function isMutationOptionsCall(node: Node | null | undefined) {
  if (node?.type !== 'CallExpression') return false
  const callee = node.callee
  if (callee.type === 'Identifier') return MUTATION_OPTIONS_HELPER.test(callee.name)
  return (
    callee.type === 'MemberExpression' &&
    !callee.computed &&
    callee.property.type === 'Identifier' &&
    (callee.property.name === 'mutationOptions' ||
      MUTATION_OPTIONS_HELPER.test(callee.property.name))
  )
}

function unwrap(node: Node): Node {
  let current = node as Node & { expression?: Node }
  while (
    current.type === 'ChainExpression' ||
    (current.type as string) === 'TSNonNullExpression' ||
    (current.type as string) === 'TSAsExpression' ||
    (current.type as string) === 'TSSatisfiesExpression' ||
    (current.type as string) === 'ParenthesizedExpression'
  )
    current = current.expression as Node & { expression?: Node }
  return current
}

/**
 * The procedure path below a root identifier: `consoleClient.apps.byAppId.put` yields
 * `['apps', 'byAppId', 'put']`. Returns `undefined` for another root or a computed segment.
 */
function procedurePath(node: Node, root: string) {
  const path: string[] = []
  let current = unwrap(node)
  while (current.type === 'MemberExpression') {
    if (current.computed || current.property.type !== 'Identifier') return undefined
    path.unshift(current.property.name)
    current = unwrap(current.object as Node)
  }
  return current.type === 'Identifier' && current.name === root ? path : undefined
}

/** Matches `consoleClient.<path>.post|put|patch|delete`, the imperative write procedures. */
function isConsoleClientWriteMember(node: Node) {
  const member = unwrap(node)
  if (
    member.type !== 'MemberExpression' ||
    member.computed ||
    member.property.type !== 'Identifier' ||
    !WRITE_METHODS.has(member.property.name)
  )
    return false
  let object = unwrap(member.object as Node)
  while (object.type === 'MemberExpression') object = unwrap(object.object as Node)
  return object.type === 'Identifier' && object.name === 'consoleClient'
}

function enclosingMutationFn(node: Node) {
  for (let current = node.parent as Node | null; current; current = current.parent as Node | null) {
    if (
      current.type === 'Property' &&
      propertyName(current) === 'mutationFn' &&
      current.parent.type === 'ObjectExpression'
    )
      return current
  }
  return undefined
}

/**
 * The procedure path of a generated console factory call, `consoleQuery.<path>.mutationOptions()`.
 * TanStack's identity helper, bare or through a namespace such as `ReactQuery.mutationOptions()`,
 * and project `*MutationOptions()` wrappers do not promise to keep the key and policy.
 */
function generatedFactoryPath(node: Node | null | undefined) {
  if (node?.type !== 'CallExpression') return undefined
  const callee = unwrap(node.callee as Node)
  if (
    callee.type !== 'MemberExpression' ||
    callee.computed ||
    callee.property.type !== 'Identifier' ||
    callee.property.name !== 'mutationOptions'
  )
    return undefined
  const path = procedurePath(callee.object as Node, 'consoleQuery')
  // Reject a factory reached directly on the root: `consoleQuery.mutationOptions()` names no procedure.
  return path?.length ? path : undefined
}

function propertyName(node: Node) {
  if (node.type !== 'Property' || node.computed) return undefined
  if (node.key.type === 'Identifier') return node.key.name
  if (node.key.type === 'Literal' && typeof node.key.value === 'string') return node.key.value
  return undefined
}

type Scope = ReturnType<Rule.RuleContext['sourceCode']['getScope']>

function variableOf(identifier: Node, scope: Scope) {
  if (identifier.type !== 'Identifier') return undefined
  for (let current: Scope | null = scope; current; current = current.upper) {
    const variable = current.set.get(identifier.name)
    if (variable) return variable
  }
  return undefined
}

/**
 * Whether a factory call provably leaves the generated `mutationKey` alone. Its options argument is
 * out of sight at the spread site, so anything but an object literal of named properties (a
 * binding, a spread, a computed key) may carry a replacement key.
 */
function keepsGeneratedKey(call: Node) {
  if (call.type !== 'CallExpression') return false
  const options = call.arguments[0] as Node | undefined
  if (!options) return true
  if (options.type !== 'ObjectExpression') return false
  return (options.properties as Node[]).every((property) => {
    const name = propertyName(property)
    return name !== undefined && name !== 'mutationKey'
  })
}

/** A spread argument that is a generated factory call, directly or through a `const` binding. */
function spreadFactoryCall(argument: Node, scope: Scope) {
  let node: Node | null | undefined = unwrap(argument)
  if (node.type === 'Identifier') {
    const definitions = variableOf(node, scope)?.defs
    const definition = definitions?.length === 1 ? definitions[0] : undefined
    if (definition?.type !== 'Variable' || definition.parent?.kind !== 'const') return undefined
    const declarator = definition.node as Node
    if (declarator.type !== 'VariableDeclarator' || declarator.id.type !== 'Identifier')
      return undefined
    node = declarator.init ? unwrap(declarator.init as Node) : undefined
  }
  return node && generatedFactoryPath(node) ? node : undefined
}

/** The procedure path of a spread generated factory call that keeps the generated key. */
function spreadFactoryPath(argument: Node, scope: Scope) {
  const call = spreadFactoryCall(argument, scope)
  return call && keepsGeneratedKey(call) ? generatedFactoryPath(call) : undefined
}

/**
 * Whether a later spread of generated options provably replaces `mutationFn`, as in
 * `{ mutationFn, ...consoleQuery.x.post.mutationOptions() }`. The factory always supplies its own
 * `mutationFn`, so the handwritten one never runs; whatever the factory was given is checked at the
 * factory call itself.
 */
function isOverwrittenByGeneratedSpread(mutationFn: Node, scope: Scope) {
  const options = mutationFn.parent as Node | null
  if (options?.type !== 'ObjectExpression') return false
  const properties = options.properties as Node[]
  return properties
    .slice(properties.indexOf(mutationFn) + 1)
    .some(
      (property) =>
        property.type === 'SpreadElement' &&
        spreadFactoryCall(property.argument as Node, scope) !== undefined,
    )
}

/**
 * The generated procedure whose key and policy still surround `mutationFn`, when it only swaps the
 * request inside generated options:
 *
 * - `consoleQuery.x.post.mutationOptions({ mutationFn })`: the factory supplies the oRPC
 *   `mutationKey` and composes the procedure policy around the caller's callbacks, unless the same
 *   object replaces `mutationKey` or may do so through a spread or a computed key.
 * - `{ ...consoleQuery.x.post.mutationOptions(), mutationFn }`: the spread carries the key and the
 *   policy callbacks, unless the factory call itself or a later property or spread replaces them.
 */
function generatedProcedurePath(mutationFn: Node, scope: Scope) {
  const options = mutationFn.parent as Node | null
  if (options?.type !== 'ObjectExpression') return undefined
  const properties = options.properties as Node[]
  const call = options.parent as Node | null
  if (call?.type === 'CallExpression' && call.arguments[0] === options) {
    const path = generatedFactoryPath(call)
    if (path) return keepsGeneratedKey(call) ? path : undefined
  }
  let path: string[] | undefined
  let seenMutationFn = false
  for (const property of properties) {
    if (property.type === 'SpreadElement') {
      // A spread after `mutationFn` may replace it or the key, so nothing vouches for this write.
      if (seenMutationFn) return undefined
      // Any other spread may carry its own key or callbacks, so only the last one can vouch.
      path = spreadFactoryPath(property.argument as Node, scope)
      continue
    }
    if (property === mutationFn) seenMutationFn = true
    if (!path) continue
    const name = propertyName(property)
    // An unnamed (computed) key could be anything, including the key or a callback.
    if (name === undefined || name === 'mutationKey' || CALLBACKS.has(name)) return undefined
  }
  return path
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Run console writes through `consoleQuery.*.mutationOptions()` and pass callbacks to it so the shared cache policy runs with them.',
    },
    schema: [],
    messages: {
      spreadOverride:
        'Spreading `mutationOptions()` and then setting `{{name}}` replaces the shared cache policy. Pass `{{name}}` to `mutationOptions({ {{name}} })` instead; the policy runs first.',
      manualPolicyCall:
        'Do not call a mutation policy callback by hand. Pass your callback to `mutationOptions()`, which runs the policy before it.',
      handwrittenWrite:
        'This `mutationFn` calls a `consoleClient` write directly, so it has no oRPC `mutationKey`, skips the procedure policy, and is invisible to automatic domain invalidation. Use `consoleQuery.*.mutationOptions()` instead.',
      foreignWrite:
        'This `mutationFn` runs inside `consoleQuery.{{procedure}}.mutationOptions()` but also calls `consoleClient.{{write}}`, whose policy never runs and which automatic domain invalidation cannot see. Run that write through its own `consoleQuery.*.mutationOptions()`.',
    },
  },
  create(context) {
    // Track bindings, not names: an unrelated `options` elsewhere is not a policy.
    const mutationOptionVariables = new Set<unknown>()
    const isMutationOptions = (node: Node) =>
      isMutationOptionsCall(node) ||
      mutationOptionVariables.has(variableOf(node, context.sourceCode.getScope(node)))
    const reportedMutationFns = new Set<Node>()
    const reportHandwrittenWrite = (node: Node, write: Node) => {
      const mutationFn = enclosingMutationFn(node)
      if (!mutationFn || mutationFn.type !== 'Property' || reportedMutationFns.has(mutationFn))
        return
      const scope = context.sourceCode.getScope(mutationFn)
      // A handwritten function that generated options replace never runs, so it bypasses nothing.
      if (isOverwrittenByGeneratedSpread(mutationFn, scope)) return
      const procedure = generatedProcedurePath(mutationFn, scope)
      if (!procedure) {
        reportedMutationFns.add(mutationFn)
        context.report({ node: mutationFn.key, messageId: 'handwrittenWrite' })
        return
      }
      // The generated key and policy belong to one procedure; they do not cover any other write.
      const writePath = procedurePath(write, 'consoleClient')
      if (writePath?.join('.') === procedure.join('.')) return
      reportedMutationFns.add(mutationFn)
      context.report({
        node: mutationFn.key,
        messageId: 'foreignWrite',
        data: {
          procedure: procedure.join('.'),
          write: writePath?.join('.') ?? context.sourceCode.getText(unwrap(write)),
        },
      })
    }
    return {
      CallExpression(node) {
        if (isConsoleClientWriteMember(node.callee as Node))
          reportHandwrittenWrite(node, node.callee as Node)
      },
      Property(node) {
        // `mutationFn: consoleClient.x.post` passes the write procedure without calling it here.
        if (propertyName(node) === 'mutationFn' && isConsoleClientWriteMember(node.value as Node))
          reportHandwrittenWrite(node.value as Node, node.value as Node)
      },
      VariableDeclarator(node) {
        if (node.id.type !== 'Identifier' || !isMutationOptionsCall(node.init as Node)) return
        const variable = variableOf(node.id as Node, context.sourceCode.getScope(node))
        if (variable) mutationOptionVariables.add(variable)
      },
      MemberExpression(node) {
        if (
          !node.computed &&
          node.property.type === 'Identifier' &&
          CALLBACKS.has(node.property.name) &&
          isMutationOptions(node.object as Node)
        )
          context.report({ node, messageId: 'manualPolicyCall' })
      },
      'ObjectExpression:exit': function (node: Node) {
        if (node.type !== 'ObjectExpression') return
        let spread = false
        for (const property of node.properties as Node[]) {
          if (property.type === 'SpreadElement') {
            const argument = property.argument as Node
            if (isMutationOptions(argument)) spread = true
            continue
          }
          const name = propertyName(property)
          if (spread && name && CALLBACKS.has(name))
            context.report({ node: property, messageId: 'spreadOverride', data: { name } })
        }
      },
    }
  },
}

export default rule
