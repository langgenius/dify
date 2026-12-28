import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'
import type { CollectedClassString } from './focus-class-utils.ts'
import {
  areBranchesMutuallyExclusive,
  CLASS_HELPER_NAMES,
  CLASS_NAME_IDENTIFIER,
  collectClassStrings,
  getCalleeName,
  isClassAttributeName,
  isFocusVariant,
  splitToken,
} from './focus-class-utils.ts'

type TransitionKind = 'color' | 'all'
type FocusOutlineKind = 'color' | 'width' | 'offset'

const TARGET_VARIANTS = new Set([
  'before',
  'after',
  'placeholder',
  'file',
  'marker',
  'selection',
  'first-line',
  'first-letter',
  'backdrop',
  '*',
  '**',
])

const OUTLINE_STYLE_KEYWORDS = new Set([
  'none',
  'hidden',
  'solid',
  'dashed',
  'dotted',
  'double',
  'auto',
])

const OUTLINE_WIDTH_PATTERN = /^(?:\d+(?:\.\d+)?|\[\d|\(length:)/u
const ARBITRARY_TARGET_PATTERN = /::|[>_+~*]/u

function normalizeBase(base: string): string {
  return base.replace(/^!/u, '').replace(/!$/u, '')
}

function getTargetKey(variants: readonly string[]): string | null {
  const targets: string[] = []
  for (const variant of variants) {
    if (variant === 'forced-colors') return null
    if (TARGET_VARIANTS.has(variant)) {
      targets.push(variant)
    } else if (variant.startsWith('[') && ARBITRARY_TARGET_PATTERN.test(variant)) {
      targets.push(variant)
    }
  }
  return targets.join(':')
}

function getOutlineTransitionKind(base: string): TransitionKind | null {
  const normalized = normalizeBase(base)
  if (normalized === 'transition' || normalized === 'transition-colors') return 'color'
  if (normalized === 'transition-all') return 'all'
  if (normalized.startsWith('transition-[') && normalized.endsWith(']')) {
    const inner = normalized.slice('transition-['.length, -1)
    const properties = inner
      .split(/[,_]/u)
      .map((part) => part.trim().toLowerCase())
      .filter(Boolean)
    if (properties.includes('all') || properties.includes('outline')) return 'all'
    if (properties.includes('outline-color')) return 'color'
  }
  return null
}

function isUnconditionalTransitionNone(variants: readonly string[], base: string): boolean {
  return variants.length === 0 && normalizeBase(base) === 'transition-none'
}

function getFocusOutlineKind(variants: readonly string[], base: string): FocusOutlineKind | null {
  if (!variants.some(isFocusVariant)) return null
  const normalized = normalizeBase(base)
  if (normalized === 'outline') return 'width'
  if (normalized.startsWith('-outline-offset-') || normalized.startsWith('outline-offset-'))
    return 'offset'
  if (!normalized.startsWith('outline-')) return null
  const value = normalized.slice('outline-'.length)
  if (OUTLINE_STYLE_KEYWORDS.has(value)) return null
  if (OUTLINE_WIDTH_PATTERN.test(value)) return 'width'
  return 'color'
}

type TransitionEntry = {
  token: string
  kind: TransitionKind
  targetKey: string
  entry: CollectedClassString
}

type FocusOutlineEntry = {
  token: string
  kind: FocusOutlineKind
  targetKey: string
  entry: CollectedClassString
}

const rule: TSESLint.RuleModule<
  'noFocusOutlineColorTransition' | 'noFocusOutlineAllTransition',
  []
> = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow pairing outline-color transitions (`transition`, `transition-colors`, `transition-all`) with focus-variant outline colors or `transition-all` with focus outlines.',
    },
    messages: {
      noFocusOutlineColorTransition:
        '`{{transitionToken}}` transitions `outline-color` in Tailwind CSS v4, causing `{{outlineToken}}` to flash from `currentColor` on focus. Move the outline color to rest (for example `outline-state-accent-solid`) or narrow the transition properties.',
      noFocusOutlineAllTransition:
        '`{{transitionToken}}` animates outline properties when `{{outlineToken}}` activates on focus. Narrow the transition (for example `transition-colors` with the outline color set at rest, or `transition-[background-color,border-color]`).',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const seen = new Set<TSESTree.Node>()

    function checkExpression(root: TSESTree.Node | null | undefined) {
      const strings: CollectedClassString[] = []
      collectClassStrings(root, seen, [], strings)
      if (strings.length === 0) return

      const transitions: TransitionEntry[] = []
      const focusOutlines: FocusOutlineEntry[] = []
      const disabledTargets = new Set<string>()

      for (const entry of strings) {
        for (const token of entry.value.split(/\s+/u)) {
          if (!token) continue
          const { variants, base } = splitToken(token)
          if (isUnconditionalTransitionNone(variants, base) && entry.branches.length === 0) {
            disabledTargets.add('')
            continue
          }
          const targetKey = getTargetKey(variants)
          if (targetKey === null) continue

          if (!variants.includes('motion-reduce')) {
            const transitionKind = getOutlineTransitionKind(base)
            if (transitionKind) {
              transitions.push({ token, kind: transitionKind, targetKey, entry })
              continue
            }
          }

          const outlineKind = getFocusOutlineKind(variants, base)
          if (outlineKind) {
            focusOutlines.push({ token, kind: outlineKind, targetKey, entry })
          }
        }
      }

      if (transitions.length === 0 || focusOutlines.length === 0) return

      const reportedNodes = new Set<TSESTree.Node>()
      for (const outline of focusOutlines) {
        if (disabledTargets.has(outline.targetKey) || reportedNodes.has(outline.entry.node))
          continue

        const matchingTransition = transitions.find((transition) => {
          if (transition.targetKey !== outline.targetKey) return false
          if (areBranchesMutuallyExclusive(transition.entry.branches, outline.entry.branches))
            return false
          return transition.kind === 'all' || outline.kind === 'color'
        })

        if (!matchingTransition) continue

        reportedNodes.add(outline.entry.node)
        context.report({
          node: outline.entry.node,
          messageId:
            matchingTransition.kind === 'all' && outline.kind !== 'color'
              ? 'noFocusOutlineAllTransition'
              : 'noFocusOutlineColorTransition',
          data: {
            transitionToken: matchingTransition.token,
            outlineToken: outline.token,
          },
        })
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
