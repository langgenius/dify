import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const CLASS_HELPER_NAMES = new Set(['cn', 'clsx', 'cva', 'twMerge', 'twJoin'])
const CLASS_NAME_IDENTIFIER = /^className$|ClassName$|ClassNames$|Classes$|Variants$/u

const FOCUS_VARIANT_NAMES = new Set([
  'focus',
  'focus-visible',
  'focus-within',
  'has-focus',
  'has-focus-visible',
  'has-focus-within',
  'group-focus',
  'group-focus-visible',
  'group-focus-within',
  'peer-focus',
  'peer-focus-visible',
  'peer-focus-within',
])

const RING_UTILITY_PATTERN = /^(?:inset-)?ring(?:-|$)/u
const QUOTED_LITERAL_PATTERN = /'[^']*'|"[^"]*"/gu
const ARBITRARY_FOCUS_PATTERN = /:focus(?:-visible|-within)?(?![\w-])/u

function splitToken(token: string): { variants: string[]; base: string } {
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

function isFocusVariant(variant: string): boolean {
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

function isFocusRingToken(token: string): boolean {
  if (!token.includes(':') || !token.includes('ring')) return false
  const { variants, base } = splitToken(token)
  if (!variants.some(isFocusVariant)) return false
  const normalized = base.replace(/^!/u, '').replace(/!$/u, '').replace(/^-/u, '')
  return RING_UTILITY_PATTERN.test(normalized)
}

function isClassAttributeName(name: string): boolean {
  return name === 'className' || name.endsWith('ClassName') || name.endsWith('ClassNames')
}

function getCalleeName(callee: TSESTree.Expression): string | undefined {
  if (callee.type === 'Identifier') return callee.name
  if (
    callee.type === 'MemberExpression' &&
    !callee.computed &&
    callee.property.type === 'Identifier'
  )
    return callee.property.name
  return undefined
}

function collectStringNodes(
  node: TSESTree.Node | null | undefined,
  seen: Set<TSESTree.Node>,
  out: Array<{ node: TSESTree.Node; value: string }>,
) {
  if (!node || seen.has(node)) return
  if (node.type === 'Literal') {
    if (typeof node.value === 'string') {
      seen.add(node)
      out.push({ node, value: node.value })
    }
    return
  }
  if (node.type === 'TemplateLiteral') {
    for (const quasi of node.quasis) {
      if (seen.has(quasi)) continue
      seen.add(quasi)
      out.push({ node: quasi, value: quasi.value.cooked ?? quasi.value.raw })
    }
    for (const expression of node.expressions) collectStringNodes(expression, seen, out)
    return
  }
  if (node.type === 'JSXExpressionContainer') {
    if (node.expression.type !== 'JSXEmptyExpression')
      collectStringNodes(node.expression, seen, out)
    return
  }
  if (node.type === 'CallExpression') {
    for (const argument of node.arguments) collectStringNodes(argument, seen, out)
    return
  }
  if (node.type === 'ConditionalExpression') {
    collectStringNodes(node.consequent, seen, out)
    collectStringNodes(node.alternate, seen, out)
    return
  }
  if (node.type === 'LogicalExpression') {
    collectStringNodes(node.left, seen, out)
    collectStringNodes(node.right, seen, out)
    return
  }
  if (node.type === 'ArrayExpression') {
    for (const element of node.elements) collectStringNodes(element, seen, out)
    return
  }
  if (node.type === 'SpreadElement') {
    collectStringNodes(node.argument, seen, out)
    return
  }
  if (node.type === 'BinaryExpression' && node.operator === '+') {
    collectStringNodes(node.left, seen, out)
    collectStringNodes(node.right, seen, out)
    return
  }
  if (node.type === 'ArrowFunctionExpression' || node.type === 'FunctionExpression') {
    if (node.body.type === 'BlockStatement') {
      for (const statement of node.body.body) {
        if (statement.type === 'ReturnStatement') collectStringNodes(statement.argument, seen, out)
      }
    } else {
      collectStringNodes(node.body, seen, out)
    }
    return
  }
  if (node.type === 'ObjectExpression') {
    for (const property of node.properties) {
      if (property.type === 'Property') {
        collectStringNodes(property.key, seen, out)
        collectStringNodes(property.value, seen, out)
      } else if (property.type === 'SpreadElement') {
        collectStringNodes(property.argument, seen, out)
      }
    }
    return
  }
  if (
    node.type === 'TSAsExpression' ||
    node.type === 'TSSatisfiesExpression' ||
    node.type === 'TSNonNullExpression'
  ) {
    collectStringNodes(node.expression, seen, out)
  }
}

const rule: TSESLint.RuleModule<'noFocusRing', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow Tailwind `ring`/`inset-ring` utilities on focus variants; use `outline` utilities instead.',
    },
    messages: {
      noFocusRing:
        'Use outline utilities (for example `focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid`, or `-outline-offset-2` for inset) instead of `{{token}}` for focus indicators.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const seen = new Set<TSESTree.Node>()

    function checkExpression(root: TSESTree.Node | null | undefined) {
      const strings: Array<{ node: TSESTree.Node; value: string }> = []
      collectStringNodes(root, seen, strings)
      for (const { node, value } of strings) {
        for (const token of value.split(/\s+/u)) {
          if (isFocusRingToken(token)) {
            context.report({
              node,
              messageId: 'noFocusRing',
              data: { token },
            })
            break
          }
        }
      }
    }

    return {
      JSXAttribute(node) {
        if (node.name.type !== 'JSXIdentifier' || !isClassAttributeName(node.name.name)) return
        checkExpression(node.value)
      },
      CallExpression(node) {
        const calleeName = getCalleeName(node.callee)
        if (!calleeName || !CLASS_HELPER_NAMES.has(calleeName)) return
        for (const argument of node.arguments) checkExpression(argument)
      },
      VariableDeclarator(node) {
        if (node.id.type !== 'Identifier' || !CLASS_NAME_IDENTIFIER.test(node.id.name)) return
        checkExpression(node.init)
      },
      Property(node) {
        if (
          node.key.type === 'Identifier' &&
          !node.computed &&
          CLASS_NAME_IDENTIFIER.test(node.key.name)
        )
          checkExpression(node.value)
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
