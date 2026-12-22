import type { AgentV2NodeType } from '../nodes/agent-v2/types'
import type { HumanInputSharedNodeType } from '../nodes/human-input/shared/types'
import type { CaseItem, Condition, IfElseNodeType } from '../nodes/if-else/types'
import type { QuestionClassifierNodeType } from '../nodes/question-classifier/types'
import type { Edge, Node } from '../types'
import type { SchematicCopy } from './copy'
import type { SchematicEdgeBranch } from './types'
import { ErrorHandleTypeEnum } from '../nodes/_base/components/error-handle/types'
import { isSystemVar } from '../nodes/_base/components/variable/var-prefix'
import { hasAgentV2OutputRoutes } from '../nodes/agent-v2/types'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '../nodes/human-input/shared/constants'
import { ComparisonOperator } from '../nodes/if-else/types'
import { comparisonOperatorNotRequireValue } from '../nodes/if-else/utils'
import { BlockEnum } from '../types'

const SHORT_LABEL_MAX_LEN = 26

const COMPACT_OPERATOR_SYMBOLS: Partial<Record<ComparisonOperator, string>> = {
  [ComparisonOperator.equal]: '=',
  [ComparisonOperator.notEqual]: '≠',
  [ComparisonOperator.largerThan]: '>',
  [ComparisonOperator.lessThan]: '<',
  [ComparisonOperator.largerThanOrEqual]: '≥',
  [ComparisonOperator.lessThanOrEqual]: '≤',
  [ComparisonOperator.is]: '=',
  [ComparisonOperator.isNot]: '≠',
  [ComparisonOperator.contains]: '∋',
  [ComparisonOperator.notContains]: '∌',
  [ComparisonOperator.startWith]: 'starts',
  [ComparisonOperator.endWith]: 'ends',
  [ComparisonOperator.empty]: 'is empty',
  [ComparisonOperator.notEmpty]: 'not empty',
  [ComparisonOperator.isNull]: 'is null',
  [ComparisonOperator.isNotNull]: 'not null',
  [ComparisonOperator.in]: 'in',
  [ComparisonOperator.notIn]: 'not in',
  [ComparisonOperator.allOf]: 'all of',
  [ComparisonOperator.exists]: 'exists',
  [ComparisonOperator.notExists]: 'not exists',
}

function truncateText(text: string, maxLength: number): string {
  const normalized = text.replace(/\s+/g, ' ').trim()
  if (normalized.length <= maxLength) return normalized
  return `${normalized.slice(0, Math.max(1, maxLength - 1))}…`
}

function formatVariableSelector(
  selector: string[] | undefined,
  nodeTitleById: Map<string, string>,
): string {
  if (!selector || selector.length === 0) return ''
  if (isSystemVar(selector)) return selector.join('.')
  const fieldPath = selector.slice(1).join('.')
  const ownerTitle = nodeTitleById.get(selector[0] ?? '')
  if (ownerTitle && fieldPath) return `${ownerTitle}.${fieldPath}`
  return fieldPath || ownerTitle || selector.join('.')
}

function formatConditionValue(value: Condition['value']): string {
  if (Array.isArray(value)) return value.join(', ')
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (typeof value === 'number') return String(value)
  if (typeof value !== 'string') return ''
  return value.replace(/\{\{#([^#]*)#\}\}/g, (_, path: string) => {
    const parts = path.split('.')
    if (isSystemVar(parts)) return `{{${path}}}`
    return `{{${parts.slice(1).join('.')}}}`
  })
}

function formatSingleCondition(
  condition: Condition,
  nodeTitleById: Map<string, string>,
  copy: SchematicCopy,
): string {
  const variable = formatVariableSelector(condition.variable_selector, nodeTitleById)
  const operator = condition.comparison_operator

  if (!variable && !operator) return copy.conditionUnset

  const opText = operator ? (COMPACT_OPERATOR_SYMBOLS[operator] ?? operator) : ''

  if (condition.sub_variable_condition && !comparisonOperatorNotRequireValue(operator)) {
    const subJoiner = condition.sub_variable_condition.logical_operator === 'or' ? ' OR ' : ' AND '
    const subParts = condition.sub_variable_condition.conditions
      .map((sub) => {
        const subKey = sub.key || formatVariableSelector(sub.variable_selector, nodeTitleById)
        const subOp = sub.comparison_operator
          ? (COMPACT_OPERATOR_SYMBOLS[sub.comparison_operator] ?? sub.comparison_operator)
          : ''
        const subVal = comparisonOperatorNotRequireValue(sub.comparison_operator)
          ? ''
          : formatConditionValue(sub.value)
        return [subKey, subOp, subVal].filter(Boolean).join(' ')
      })
      .filter(Boolean)
    if (subParts.length > 0) {
      const inner = subParts.join(subJoiner)
      return variable ? `${variable} (${inner})` : inner
    }
  }

  if (comparisonOperatorNotRequireValue(operator)) {
    return [variable, opText].filter(Boolean).join(' ') || copy.conditionUnset
  }

  const formattedVal = formatConditionValue(condition.value)
  const expr = [variable, opText, formattedVal].filter(Boolean).join(' ')
  return expr || copy.conditionUnset
}

function buildCaseBranch(
  caseItem: CaseItem,
  caseIndex: number,
  totalCases: number,
  nodeTitleById: Map<string, string>,
  copy: SchematicCopy,
): SchematicEdgeBranch {
  const label = caseIndex === 0 ? 'IF' : totalCases > 2 ? `ELIF ${caseIndex}` : 'ELIF'
  const conditions = caseItem.conditions ?? []
  const joiner = caseItem.logical_operator === 'or' ? ' OR ' : ' AND '

  if (conditions.length === 0) {
    return {
      shortLabel: label,
      details: [`${label}: ${copy.conditionUnset}`],
      kind: 'condition',
      order: caseIndex,
    }
  }

  const fullConditions = conditions.map((c) => formatSingleCondition(c, nodeTitleById, copy))
  const details =
    fullConditions.length === 1
      ? [`${label}: ${fullConditions[0]}`]
      : [
          `${label} (${caseItem.logical_operator.toUpperCase()}):`,
          ...fullConditions.map((line, i) => (i === 0 ? line : `${joiner.trim()} ${line}`)),
        ]

  return {
    shortLabel: label,
    details,
    kind: 'condition',
    order: caseIndex,
  }
}

export function extractEdgeBranch(
  edge: Edge,
  sourceNode: Node | undefined,
  nodeTitleById: Map<string, string>,
  copy: SchematicCopy,
): SchematicEdgeBranch | undefined {
  if (!sourceNode?.data) return undefined

  const sourceData = sourceNode.data
  const handleId = edge.sourceHandle

  if (handleId === ErrorHandleTypeEnum.failBranch) {
    return {
      shortLabel: copy.failureLabel,
      details: [copy.failureLabel],
      kind: 'failure',
      order: 999,
    }
  }

  if (sourceData.type === BlockEnum.IfElse) {
    const ifElseData = sourceData as IfElseNodeType
    const cases = ifElseData.cases ?? []

    if (handleId === 'false') {
      return {
        shortLabel: 'ELSE',
        details: [`ELSE: ${copy.elseDetail}`],
        kind: 'else',
        order: cases.length + 1,
      }
    }

    const matchedIndex = cases.findIndex((c) => c.case_id === handleId)
    if (matchedIndex >= 0) {
      return buildCaseBranch(cases[matchedIndex]!, matchedIndex, cases.length, nodeTitleById, copy)
    }

    // Legacy single-condition if-else nodes using handleId === 'true'
    if (handleId === 'true' && ifElseData.conditions) {
      return buildCaseBranch(
        {
          case_id: 'true',
          logical_operator: ifElseData.logical_operator ?? 'and',
          conditions: ifElseData.conditions,
        },
        0,
        1,
        nodeTitleById,
        copy,
      )
    }
  }

  if (sourceData.type === BlockEnum.QuestionClassifier) {
    const classifierData = sourceData as QuestionClassifierNodeType
    const classes = classifierData.classes ?? []
    const classIndex = classes.findIndex((item) => item.id === handleId)
    if (classIndex >= 0) {
      const topicName = classes[classIndex]?.name?.trim()
      const label = `Class ${classIndex + 1}`
      return {
        shortLabel: label,
        details: topicName ? [`${label}: ${topicName}`] : [label],
        kind: 'classifier',
        order: classIndex,
      }
    }
  }

  if (sourceData.type === BlockEnum.HumanInput || sourceData.type === BlockEnum.HumanInputV2) {
    const humanData = sourceData as HumanInputSharedNodeType
    const actions = humanData.user_actions ?? []
    if (handleId === HUMAN_INPUT_TIMEOUT_HANDLE) {
      return {
        shortLabel: copy.timeoutLabel,
        details: [copy.timeoutLabel],
        kind: 'timeout',
        order: actions.length + 1,
      }
    }
    const actionIndex = actions.findIndex((action) => action.id === handleId)
    if (actionIndex >= 0) {
      const actionTitle = actions[actionIndex]?.title?.trim() || handleId || ''
      return {
        shortLabel: truncateText(actionTitle, SHORT_LABEL_MAX_LEN),
        details: [actionTitle],
        kind: 'action',
        order: actionIndex,
      }
    }
  }

  if (hasAgentV2OutputRoutes(sourceData)) {
    const agentData = sourceData as AgentV2NodeType
    const routes = agentData.agent_output_routes?.routes ?? []
    const routeIndex = routes.findIndex((route) => route.id === handleId)
    if (routeIndex >= 0) {
      const routeLabel = routes[routeIndex]?.label?.trim() || `Route ${routeIndex + 1}`
      return {
        badge: `R${routeIndex + 1}`,
        shortLabel: truncateText(routeLabel, SHORT_LABEL_MAX_LEN),
        details: [routeLabel],
        kind: 'route',
        order: routeIndex,
      }
    }
  }

  // Fallback for any other multi-branch node exposing _targetBranches
  if (handleId && handleId !== 'source' && sourceData._targetBranches?.length) {
    const branchIndex = sourceData._targetBranches.findIndex((branch) => branch.id === handleId)
    if (branchIndex >= 0) {
      const name = sourceData._targetBranches[branchIndex]?.name?.trim()
      if (name) {
        return {
          shortLabel: truncateText(name, SHORT_LABEL_MAX_LEN),
          details: [name],
          kind: 'route',
          order: branchIndex,
        }
      }
    }
  }

  return undefined
}
