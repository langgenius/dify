import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import type { CollectedClassString } from './focus-class-utils.ts'
import {
  CLASS_HELPER_NAMES,
  CLASS_NAME_IDENTIFIER,
  collectClassStrings,
  getCalleeName,
  isClassAttributeName,
  isFocusVariant,
  splitToken,
} from './focus-class-utils.ts'

const RING_UTILITY_PATTERN = /^(?:inset-)?ring(?:-|$)/u

function isFocusRingToken(token: string): boolean {
  if (!token.includes(':') || !token.includes('ring')) return false
  const { variants, base } = splitToken(token)
  if (!variants.some(isFocusVariant)) return false
  const normalized = base.replace(/^!/u, '').replace(/!$/u, '').replace(/^-/u, '')
  return RING_UTILITY_PATTERN.test(normalized)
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
        'Use outline utilities (for example `outline-offset-0 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid`, or `-outline-offset-2` for inset) instead of `{{token}}` for focus indicators.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const seen = new Set<TSESTree.Node>()

    function checkExpression(root: TSESTree.Node | null | undefined) {
      const strings: CollectedClassString[] = []
      collectClassStrings(root, seen, [], strings)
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
        checkExpression(node)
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
