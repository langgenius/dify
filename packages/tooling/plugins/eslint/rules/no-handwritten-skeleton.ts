import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import type { CollectedClassString } from './focus-class-utils.ts'
import {
  areBranchesMutuallyExclusive,
  collectClassStrings,
  getPropertyKeyName,
  splitToken,
} from './focus-class-utils.ts'

type ClassToken = Omit<CollectedClassString, 'value'> & {
  base: string
  token: string
  variants: string[]
}

function toClassTokens({ branches, node, value }: CollectedClassString): ClassToken[] {
  return value
    .split(/\s+/u)
    .filter(Boolean)
    .map((token) => {
      const { base, variants } = splitToken(token)
      return { base: base.replace(/^!|!$/gu, ''), branches, node, token, variants }
    })
}

/** The text color is a placeholder fill only once it is faded; solid, it also draws dots and icons. */
function findPlaceholderToken(tokens: ClassToken[], reported: ReadonlySet<TSESTree.Node>) {
  const isFaded = (color: ClassToken) =>
    tokens.some(
      ({ base, branches, variants }) =>
        variants.length === 0 &&
        base.startsWith('opacity-') &&
        !areBranchesMutuallyExclusive(branches, color.branches),
    )
  return tokens.find(
    (token) =>
      // A constant used by several elements is one place to fix.
      !reported.has(token.node) &&
      (token.base === 'animate-pulse' ||
        (token.variants.length === 0 &&
          (token.base.startsWith('bg-text-quaternary/') ||
            (token.base === 'bg-text-quaternary' && isFaded(token))))),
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

    function getConstantValue(identifier: TSESTree.Identifier) {
      let scope: TSESLint.Scope.Scope | null = context.sourceCode.getScope(identifier)
      while (scope && !scope.set.has(identifier.name)) scope = scope.upper
      const definition = scope?.set.get(identifier.name)?.defs[0]
      return definition?.type === 'Variable' &&
        definition.parent.kind === 'const' &&
        definition.node.id.type === 'Identifier'
        ? (definition.node.init ?? undefined)
        : undefined
    }

    /** Follows constants of this file, which would otherwise hide the class. */
    function resolveClassValue(node: TSESTree.Identifier | TSESTree.MemberExpression) {
      if (node.type === 'Identifier') return getConstantValue(node)
      if (node.computed || node.object.type !== 'Identifier') return undefined
      let object = getConstantValue(node.object)
      if (object?.type === 'TSAsExpression' || object?.type === 'TSSatisfiesExpression')
        object = object.expression
      if (object?.type !== 'ObjectExpression') return undefined
      const name = getPropertyKeyName(node.property, false)
      for (const property of object.properties) {
        if (
          property.type === 'Property' &&
          getPropertyKeyName(property.key, property.computed) === name
        )
          return property.value
      }
      return undefined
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
        collectClassStrings(className.value, new Set(), [], strings, resolveClassValue)
        const placeholder = findPlaceholderToken(strings.flatMap(toClassTokens), reported)
        if (!placeholder) return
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
