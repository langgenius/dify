import type { AST, Rule } from 'eslint'
import { getDisableDirectives } from '../utils.ts'

const SELF_RULE = 'dify/no-restricted-disable'

const META_GOVERNANCE_RULES = new Set([
  SELF_RULE,
  'dify/no-file-wide-disable',
  'dify/require-disable-directive-description',
  'unicorn/no-abusive-eslint-disable',
])

type NoRestrictedDisableOptions = {
  allow?: string[]
  hints?: Record<string, string>
}

type DisableDirective = ReturnType<typeof getDisableDirectives>[number]

type SelfDisableSpans = {
  blockIntervals: Array<[number, number]>
  disabledLines: Set<number>
  unclosedStart: number | null
}

function parseRuleList(value: string) {
  return value
    .split(',')
    .map((ruleName) => ruleName.trim())
    .filter(Boolean)
}

function getSelfDisableSpans(directives: DisableDirective[]): SelfDisableSpans {
  const blockIntervals: Array<[number, number]> = []
  const disabledLines = new Set<number>()
  const pendingDisables: DisableDirective[] = []
  let unclosedStart: number | null = null

  for (const directive of directives) {
    if (!directive.node.value.trimStart().startsWith('oxlint-')) continue
    const rules = parseRuleList(directive.value)
    if (directive.type === 'disable-line') {
      if (rules.includes(SELF_RULE) && directive.node.loc)
        disabledLines.add(directive.node.loc.start.line)
    } else if (directive.type === 'disable') {
      if (rules.includes(SELF_RULE) || rules.length === 0) pendingDisables.push(directive)
    } else if (directive.type === 'enable') {
      if (rules.length === 0 || rules.includes(SELF_RULE)) {
        while (pendingDisables.length > 0) {
          const opened = pendingDisables.pop()!
          if (opened.node.range && directive.node.range)
            blockIntervals.push([opened.node.range[0], directive.node.range[1]])
        }
      }
    }
  }

  for (const unclosed of pendingDisables) {
    if (unclosed.node.range) {
      const start = unclosed.node.range[0]
      unclosedStart = unclosedStart === null ? start : Math.min(unclosedStart, start)
    }
  }

  return { blockIntervals, disabledLines, unclosedStart }
}

function isPointMasked(offset: number, line: number, spans: SelfDisableSpans) {
  return (
    spans.disabledLines.has(line) ||
    (spans.unclosedStart !== null && offset >= spans.unclosedStart) ||
    spans.blockIntervals.some(([start, end]) => offset >= start && offset < end)
  )
}

function getReportTarget(
  directive: DisableDirective,
  directives: DisableDirective[],
  spans: SelfDisableSpans,
  lines: string[],
): { node: AST.Token } | { loc: AST.SourceLocation } {
  const range = directive.node.range
  const loc = directive.node.loc
  if (!range || !loc || !isPointMasked(range[0], loc.start.line, spans))
    return { node: directive.node }

  let offset = 0
  for (let index = 0; index < lines.length; index++) {
    const lineNumber = index + 1
    if (!isPointMasked(offset, lineNumber, spans)) {
      return {
        loc: {
          start: { line: lineNumber, column: 0 },
          end: { line: lineNumber, column: 0 },
        },
      }
    }
    offset += lines[index]!.length + 1
  }

  for (const candidate of directives) {
    if (candidate.type !== 'enable' || !candidate.node.range || !candidate.node.loc) continue
    const endOffset = candidate.node.range[1]
    const endPos = candidate.node.loc.end
    if (!isPointMasked(endOffset, endPos.line, spans)) {
      return {
        loc: {
          start: endPos,
          end: endPos,
        },
      }
    }
  }

  // When an unclosed self-disable covers the entire file (even alongside disable-line),
  // a zero-width start-of-file anchor survives Oxlint's half-open disable filtering.
  return {
    loc: {
      start: { line: 1, column: 0 },
      end: { line: 1, column: 0 },
    },
  }
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description: 'Restrict inline lint disable directives to an explicit allowlist of rules.',
    },
    schema: [
      {
        type: 'object',
        properties: {
          allow: {
            type: 'array',
            items: { type: 'string' },
          },
          hints: {
            type: 'object',
            additionalProperties: { type: 'string' },
          },
        },
        additionalProperties: false,
      },
    ],
    messages: {
      metaRule: "Inline disabling meta-governance rule '{{rule}}' is permanently forbidden.",
      restrictedRule:
        "Inline disabling '{{rule}}' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
      restrictedRuleWithHint: "Inline disabling '{{rule}}' is not allowed. {{hint}}",
    },
  },
  create(context) {
    const options = (context.options[0] ?? {}) as NoRestrictedDisableOptions
    const allowedRules = new Set(options.allow ?? [])
    const hints = options.hints ?? {}

    return {
      Program() {
        const directives = getDisableDirectives(context.sourceCode)
        const selfDisableSpans = getSelfDisableSpans(directives)

        for (const directive of directives) {
          if (directive.type === 'enable') continue
          const rules = parseRuleList(directive.value)
          if (!rules.length) continue

          const reportTarget = getReportTarget(
            directive,
            directives,
            selfDisableSpans,
            context.sourceCode.lines,
          )

          for (const ruleName of rules) {
            if (META_GOVERNANCE_RULES.has(ruleName)) {
              context.report({
                ...reportTarget,
                messageId: 'metaRule',
                data: { rule: ruleName },
              })
              continue
            }

            if (allowedRules.has(ruleName)) continue

            const hint = Object.hasOwn(hints, ruleName) ? hints[ruleName] : undefined
            context.report({
              ...reportTarget,
              messageId: hint ? 'restrictedRuleWithHint' : 'restrictedRule',
              data: hint ? { rule: ruleName, hint } : { rule: ruleName },
            })
          }
        }
      },
    }
  },
}

export default rule
