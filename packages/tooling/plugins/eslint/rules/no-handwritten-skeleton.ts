import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import type { CollectedClassString } from './focus-class-utils.ts'
import { collectClassStrings, splitToken } from './focus-class-utils.ts'

type ClassToken = { base: string; variants: string[]; node: TSESTree.Node; token: string }

function toClassTokens({ node, value }: CollectedClassString): ClassToken[] {
  return value
    .split(/\s+/u)
    .filter(Boolean)
    .map((token) => {
      const { base, variants } = splitToken(token)
      return { base: base.replace(/^!|!$/gu, ''), variants, node, token }
    })
}

/** The text color is a placeholder fill only once it is faded; solid, it also draws dots and icons. */
function findPlaceholderToken(tokens: ClassToken[]) {
  const isFaded = tokens.some(
    ({ base, variants }) => variants.length === 0 && base.startsWith('opacity-'),
  )
  return tokens.find(
    ({ base, variants }) =>
      base === 'animate-pulse' ||
      (variants.length === 0 &&
        (base.startsWith('bg-text-quaternary/') || (base === 'bg-text-quaternary' && isFaded))),
  )
}

const rule: TSESLint.RuleModule<'handwrittenSkeleton', []> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Draw loading placeholders with Skeleton so their color, motion, and accessibility stay the same everywhere.',
    },
    messages: {
      handwrittenSkeleton:
        '`{{token}}` on <{{element}}> draws a loading placeholder by hand. Use Skeleton for a shape or SkeletonText for a line of text from @langgenius/dify-ui/skeleton.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    return {
      JSXOpeningElement(node) {
        if (node.name.type !== 'JSXIdentifier' || !/^[a-z]/u.test(node.name.name)) return
        const className = node.attributes.find(
          (attribute): attribute is TSESTree.JSXAttribute =>
            attribute.type === 'JSXAttribute' && attribute.name.name === 'className',
        )
        if (!className) return

        const strings: CollectedClassString[] = []
        collectClassStrings(className.value, new Set(), [], strings)
        const placeholder = findPlaceholderToken(strings.flatMap(toClassTokens))
        if (!placeholder) return
        context.report({
          node: placeholder.node,
          messageId: 'handwrittenSkeleton',
          data: { element: node.name.name, token: placeholder.token },
        })
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
