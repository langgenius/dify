import type { TSESTree } from '@typescript-eslint/utils'

export const CLASS_HELPER_NAMES = new Set(['cn', 'clsx', 'cva', 'twMerge', 'twJoin'])
export const CLASS_NAME_IDENTIFIER = /^className$|ClassName$|ClassNames$|Classes$|Variants$/u

const FOCUS_VARIANT_NAMES = new Set([
  'focus',
  'focus-visible',
  'focus-within',
  'has-focus',
  'has-focus-visible',
  'has-focus-within',
  'in-focus',
  'in-focus-visible',
  'in-focus-within',
  'group-focus',
  'group-focus-visible',
  'group-focus-within',
  'peer-focus',
  'peer-focus-visible',
  'peer-focus-within',
])

const QUOTED_LITERAL_PATTERN = /'[^']*'|"[^"]*"/gu
const ARBITRARY_FOCUS_PATTERN = /:focus(?:-visible|-within)?(?![\w-])/u

export function splitToken(token: string): { variants: string[]; base: string } {
  const variants: string[] = []
  let depthBracket = 0
  let depthParen = 0
  let start = 0
  for (let index = 0; index < token.length; index++) {
    const ch = token[index]
    if (ch === '[') depthBracket++
    else if (ch === ']' && depthBracket > 0) depthBracket--
    else if (ch === '(') depthParen++
    else if (ch === ')' && depthParen > 0) depthParen--
    else if (ch === ':' && depthBracket === 0 && depthParen === 0) {
      variants.push(token.slice(start, index))
      start = index + 1
    }
  }
  return { variants, base: token.slice(start) }
}

export function isFocusVariant(variant: string): boolean {
  if (FOCUS_VARIANT_NAMES.has(variant)) return true
  if (
    variant.startsWith('group-focus') ||
    variant.startsWith('peer-focus') ||
    variant.startsWith('not-focus') ||
    variant.startsWith('has-not-focus') ||
    variant.startsWith('not-has-focus')
  )
    return true
  return ARBITRARY_FOCUS_PATTERN.test(variant.replace(QUOTED_LITERAL_PATTERN, ''))
}

export function isClassAttributeName(name: string): boolean {
  return name === 'className' || name.endsWith('ClassName') || name.endsWith('ClassNames')
}

export function getCalleeName(callee: TSESTree.Expression): string | undefined {
  if (callee.type === 'Identifier') return callee.name
  if (
    callee.type === 'MemberExpression' &&
    !callee.computed &&
    callee.property.type === 'Identifier'
  )
    return callee.property.name
  return undefined
}

type BranchMarker = {
  owner: TSESTree.Node
  branch: string
}

export type CollectedClassString = {
  node: TSESTree.Node
  value: string
  branches: readonly BranchMarker[]
}

export function areBranchesMutuallyExclusive(
  left: readonly BranchMarker[],
  right: readonly BranchMarker[],
): boolean {
  for (const a of left) {
    for (const b of right) {
      if (a.owner === b.owner && a.branch !== b.branch) return true
    }
  }
  return false
}

export function getPropertyKeyName(
  key: TSESTree.PropertyName,
  computed: boolean,
): string | undefined {
  if (!computed && key.type === 'Identifier') return key.name
  if (key.type === 'Literal' && (typeof key.value === 'string' || typeof key.value === 'number'))
    return String(key.value)
  return undefined
}

/** The value a name stands for, for rules that follow constants. Without it, names are skipped. */
type ResolveClassValue = (
  node: TSESTree.Identifier | TSESTree.MemberExpression,
) => TSESTree.Node | undefined

/** A key written as a plain name is not a reference to a constant of that name. */
const isClassKey = ({ computed, key }: TSESTree.Property) => computed || key.type === 'Literal'

function collectCvaConfigStrings(
  config: TSESTree.ObjectExpression,
  seen: Set<TSESTree.Node>,
  branches: readonly BranchMarker[],
  out: CollectedClassString[],
  resolve?: ResolveClassValue,
) {
  for (const property of config.properties) {
    if (property.type !== 'Property') {
      collectClassStrings(property.argument, seen, branches, out, resolve)
      continue
    }
    const keyName = getPropertyKeyName(property.key, property.computed)
    if (keyName === 'variants' && property.value.type === 'ObjectExpression') {
      for (const group of property.value.properties) {
        if (group.type !== 'Property' || group.value.type !== 'ObjectExpression') {
          collectClassStrings(
            group.type === 'Property' ? group.value : group.argument,
            seen,
            branches,
            out,
            resolve,
          )
          continue
        }
        const groupObj = group.value
        for (const variantProp of groupObj.properties) {
          if (variantProp.type !== 'Property') {
            collectClassStrings(variantProp.argument, seen, branches, out, resolve)
            continue
          }
          const optionName = getPropertyKeyName(variantProp.key, variantProp.computed)
          const nextBranches =
            optionName !== undefined
              ? [...branches, { owner: groupObj, branch: optionName }]
              : branches
          collectClassStrings(variantProp.value, seen, nextBranches, out, resolve)
        }
      }
      continue
    }
    if (keyName === 'compoundVariants' && property.value.type === 'ArrayExpression') {
      for (const item of property.value.elements) {
        if (item?.type !== 'ObjectExpression') continue
        for (const field of item.properties) {
          if (field.type !== 'Property') continue
          const fieldName = getPropertyKeyName(field.key, field.computed)
          if (fieldName === 'class' || fieldName === 'className')
            collectClassStrings(field.value, seen, branches, out, resolve)
        }
      }
      continue
    }
    if (keyName === 'defaultVariants') continue
    collectClassStrings(property.value, seen, branches, out, resolve)
  }
}

export function collectClassStrings(
  node: TSESTree.Node | null | undefined,
  seen: Set<TSESTree.Node>,
  branches: readonly BranchMarker[],
  out: CollectedClassString[],
  resolve?: ResolveClassValue,
) {
  if (!node || seen.has(node)) return
  if (node.type === 'Identifier' || node.type === 'MemberExpression') {
    seen.add(node)
    collectClassStrings(resolve?.(node), seen, branches, out, resolve)
    return
  }
  if (node.type === 'Literal') {
    if (typeof node.value === 'string') {
      seen.add(node)
      out.push({ node, value: node.value, branches })
    }
    return
  }
  if (node.type === 'TemplateLiteral') {
    for (const quasi of node.quasis) {
      if (seen.has(quasi)) continue
      seen.add(quasi)
      out.push({ node: quasi, value: quasi.value.cooked ?? quasi.value.raw, branches })
    }
    for (const expression of node.expressions)
      collectClassStrings(expression, seen, branches, out, resolve)
    return
  }
  if (node.type === 'JSXExpressionContainer') {
    if (node.expression.type !== 'JSXEmptyExpression')
      collectClassStrings(node.expression, seen, branches, out, resolve)
    return
  }
  if (node.type === 'CallExpression') {
    const calleeName = getCalleeName(node.callee)
    if (calleeName === 'cva') {
      const [base, config] = node.arguments
      collectClassStrings(base, seen, branches, out, resolve)
      if (config?.type === 'ObjectExpression') {
        collectCvaConfigStrings(config, seen, branches, out, resolve)
      } else {
        collectClassStrings(config, seen, branches, out, resolve)
      }
      return
    }
    for (const argument of node.arguments) {
      if (argument.type === 'ObjectExpression') {
        for (const property of argument.properties) {
          if (property.type === 'Property') {
            if (isClassKey(property))
              collectClassStrings(property.key, seen, branches, out, resolve)
          } else if (property.type === 'SpreadElement') {
            collectClassStrings(property.argument, seen, branches, out, resolve)
          }
        }
      } else {
        collectClassStrings(argument, seen, branches, out, resolve)
      }
    }
    return
  }
  if (node.type === 'ConditionalExpression') {
    collectClassStrings(
      node.consequent,
      seen,
      [...branches, { owner: node, branch: 'consequent' }],
      out,
      resolve,
    )
    collectClassStrings(
      node.alternate,
      seen,
      [...branches, { owner: node, branch: 'alternate' }],
      out,
      resolve,
    )
    return
  }
  if (node.type === 'LogicalExpression') {
    // The left side of `&&` is a condition.
    if (node.operator !== '&&') collectClassStrings(node.left, seen, branches, out, resolve)
    collectClassStrings(node.right, seen, branches, out, resolve)
    return
  }
  if (node.type === 'ArrayExpression') {
    for (const element of node.elements) collectClassStrings(element, seen, branches, out, resolve)
    return
  }
  if (node.type === 'SpreadElement') {
    collectClassStrings(node.argument, seen, branches, out, resolve)
    return
  }
  if (node.type === 'BinaryExpression' && node.operator === '+') {
    collectClassStrings(node.left, seen, branches, out, resolve)
    collectClassStrings(node.right, seen, branches, out, resolve)
    return
  }
  if (node.type === 'ArrowFunctionExpression' || node.type === 'FunctionExpression') {
    if (node.body.type === 'BlockStatement') {
      for (const statement of node.body.body) {
        if (statement.type === 'ReturnStatement')
          collectClassStrings(statement.argument, seen, branches, out, resolve)
      }
    } else {
      collectClassStrings(node.body, seen, branches, out, resolve)
    }
    return
  }
  if (node.type === 'ObjectExpression') {
    for (const [index, property] of node.properties.entries()) {
      if (property.type === 'Property') {
        const keyName = getPropertyKeyName(property.key, property.computed) ?? String(index)
        const nextBranches = [...branches, { owner: node, branch: keyName }]
        if (isClassKey(property))
          collectClassStrings(property.key, seen, nextBranches, out, resolve)
        collectClassStrings(property.value, seen, nextBranches, out, resolve)
      } else if (property.type === 'SpreadElement') {
        collectClassStrings(property.argument, seen, branches, out, resolve)
      }
    }
    return
  }
  if (
    node.type === 'TSAsExpression' ||
    node.type === 'TSSatisfiesExpression' ||
    node.type === 'TSNonNullExpression'
  ) {
    collectClassStrings(node.expression, seen, branches, out, resolve)
  }
}
