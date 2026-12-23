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
    const reported = new Set<TSESTree.Node>()

    /** Constants of this file used in the class name, which would otherwise hide the class. */
    function getConstantValues(className: TSESTree.JSXAttribute) {
      return context.sourceCode
        .getScope(className)
        .references.flatMap(({ identifier, resolved }) => {
          const isInClassName =
            identifier.range[0] >= className.range[0] && identifier.range[1] <= className.range[1]
          const definition = resolved?.defs[0]
          return isInClassName &&
            definition?.type === 'Variable' &&
            definition.parent.kind === 'const' &&
            definition.node.init
            ? [definition.node.init]
            : []
        })
    }

    return {
      JSXOpeningElement(node) {
        if (node.name.type !== 'JSXIdentifier' || !/^[a-z]/u.test(node.name.name)) return
        const className = node.attributes.find(
          (attribute): attribute is TSESTree.JSXAttribute =>
            attribute.type === 'JSXAttribute' && attribute.name.name === 'className',
        )
        if (!className) return

        const strings: CollectedClassString[] = []
        const seen = new Set<TSESTree.Node>()
        for (const value of [className.value, ...getConstantValues(className)])
          collectClassStrings(value, seen, [], strings)
        const placeholder = findPlaceholderToken(strings.flatMap(toClassTokens))
        // A constant used by several elements is one place to fix.
        if (!placeholder || reported.has(placeholder.node)) return
        reported.add(placeholder.node)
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
