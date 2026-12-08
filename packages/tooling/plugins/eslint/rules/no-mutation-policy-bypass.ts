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
 * Whether `mutationFn` only swaps the request inside generated options, as in
 * `consoleQuery.x.post.mutationOptions({ mutationFn })`. The generated options still supply the
 * oRPC `mutationKey` and compose the procedure policy around the caller's callbacks, unless the
 * same object replaces `mutationKey`.
 */
function keepsGeneratedPolicy(mutationFn: Node) {
  const options = mutationFn.parent as Node | null
  if (options?.type !== 'ObjectExpression') return false
  const call = options.parent as Node | null
  if (call?.type !== 'CallExpression' || call.arguments[0] !== options) return false
  // Only the generated console factory, `consoleQuery.<path>.mutationOptions()`, keeps the key and
  // policy. TanStack's identity helper, bare or through a namespace such as
  // `ReactQuery.mutationOptions()`, and project `*MutationOptions()` wrappers do not promise to.
  const callee = unwrap(call.callee as Node)
  if (
    callee.type !== 'MemberExpression' ||
    callee.computed ||
    callee.property.type !== 'Identifier' ||
    callee.property.name !== 'mutationOptions'
  )
    return false
  let owner = unwrap(callee.object as Node)
  // Reject a factory reached directly on the root: `consoleQuery.mutationOptions()` names no procedure.
  if (owner.type !== 'MemberExpression') return false
  while (owner.type === 'MemberExpression') {
    if (owner.computed) return false
    owner = unwrap(owner.object as Node)
  }
  if (owner.type !== 'Identifier' || owner.name !== 'consoleQuery') return false
  return !options.properties.some((property) => propertyName(property as Node) === 'mutationKey')
}

function propertyName(node: Node) {
  if (node.type !== 'Property' || node.computed) return undefined
  if (node.key.type === 'Identifier') return node.key.name
  if (node.key.type === 'Literal' && typeof node.key.value === 'string') return node.key.value
  return undefined
}

function variableOf(
  identifier: Node,
  scope: ReturnType<Rule.RuleContext['sourceCode']['getScope']>,
) {
  if (identifier.type !== 'Identifier') return undefined
  for (let current: typeof scope | null = scope; current; current = current.upper) {
    const variable = current.set.get(identifier.name)
    if (variable) return variable
  }
  return undefined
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
    },
  },
  create(context) {
    // Track bindings, not names: an unrelated `options` elsewhere is not a policy.
    const mutationOptionVariables = new Set<unknown>()
    const isMutationOptions = (node: Node) =>
      isMutationOptionsCall(node) ||
      mutationOptionVariables.has(variableOf(node, context.sourceCode.getScope(node)))
    const reportedMutationFns = new Set<Node>()
    const reportHandwrittenWrite = (node: Node) => {
      const mutationFn = enclosingMutationFn(node)
      if (!mutationFn || mutationFn.type !== 'Property' || reportedMutationFns.has(mutationFn))
        return
      if (keepsGeneratedPolicy(mutationFn)) return
      reportedMutationFns.add(mutationFn)
      context.report({ node: mutationFn.key, messageId: 'handwrittenWrite' })
    }
    return {
      CallExpression(node) {
        if (isConsoleClientWriteMember(node.callee as Node)) reportHandwrittenWrite(node)
      },
      Property(node) {
        // `mutationFn: consoleClient.x.post` passes the write procedure without calling it here.
        if (propertyName(node) === 'mutationFn' && isConsoleClientWriteMember(node.value as Node))
          reportHandwrittenWrite(node.value as Node)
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
