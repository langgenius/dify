import type { Edge, Node } from '../../types'
import { ErrorHandleTypeEnum } from '../../nodes/_base/components/error-handle/types'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '../../nodes/human-input/shared/constants'
import { ComparisonOperator } from '../../nodes/if-else/types'
import { BlockEnum, VarType } from '../../types'
import { extractEdgeBranch } from '../branch-labels'
import { getSchematicCopy } from '../copy'

const copy = getSchematicCopy('en-US')

function makeNode(id: string, type: BlockEnum, extra: Record<string, unknown> = {}): Node {
  return {
    id,
    type: 'custom',
    position: { x: 0, y: 0 },
    data: {
      type,
      title: `Node ${id}`,
      desc: '',
      ...extra,
    },
  } as Node
}

function makeEdge(id: string, source: string, target: string, sourceHandle?: string | null): Edge {
  return {
    id,
    source,
    target,
    sourceHandle: sourceHandle ?? 'source',
    targetHandle: 'target',
    data: {
      sourceType: BlockEnum.IfElse,
      targetType: BlockEnum.LLM,
    },
  } as Edge
}

describe('extractEdgeBranch', () => {
  const titleMap = new Map<string, string>([
    ['start-1', 'Start'],
    ['llm-1', 'Scoring LLM'],
  ])

  it('extracts IF, ELIF, and ELSE labels with full condition details for IfElse nodes', () => {
    const ifElseNode = makeNode('if-1', BlockEnum.IfElse, {
      cases: [
        {
          case_id: 'case-1',
          logical_operator: 'and',
          conditions: [
            {
              id: 'c-1',
              varType: VarType.number,
              variable_selector: ['llm-1', 'score'],
              comparison_operator: ComparisonOperator.largerThan,
              value: '0.8',
            },
          ],
        },
        {
          case_id: 'case-2',
          logical_operator: 'or',
          conditions: [
            {
              id: 'c-2',
              varType: VarType.string,
              variable_selector: ['start-1', 'status'],
              comparison_operator: ComparisonOperator.equal,
              value: 'vip',
            },
            {
              id: 'c-3',
              varType: VarType.string,
              variable_selector: ['sys', 'query'],
              comparison_operator: ComparisonOperator.notEmpty,
              value: '',
            },
          ],
        },
      ],
    })

    const ifBranch = extractEdgeBranch(
      makeEdge('e-1', 'if-1', 't-1', 'case-1'),
      ifElseNode,
      titleMap,
      copy,
    )
    expect(ifBranch).toMatchObject({
      shortLabel: 'IF',
      kind: 'condition',
      order: 0,
    })
    expect(ifBranch?.badge).toBeUndefined()
    expect(ifBranch?.details).toEqual(['IF: Scoring LLM.score > 0.8'])

    const elifBranch = extractEdgeBranch(
      makeEdge('e-2', 'if-1', 't-2', 'case-2'),
      ifElseNode,
      titleMap,
      copy,
    )
    expect(elifBranch).toMatchObject({
      shortLabel: 'ELIF',
      kind: 'condition',
      order: 1,
    })
    expect(elifBranch?.badge).toBeUndefined()
    expect(elifBranch?.details).toEqual([
      'ELIF (OR):',
      'Start.status = vip',
      'OR sys.query not empty',
    ])

    const elseBranch = extractEdgeBranch(
      makeEdge('e-3', 'if-1', 't-3', 'false'),
      ifElseNode,
      titleMap,
      copy,
    )
    expect(elseBranch).toMatchObject({
      shortLabel: 'ELSE',
      kind: 'else',
    })
    expect(elseBranch?.badge).toBeUndefined()
    expect((elseBranch?.order ?? 0) > (elifBranch?.order ?? 0)).toBe(true)
  })

  it('extracts QuestionClassifier class labels and failure branches', () => {
    const classifier = makeNode('qc-1', BlockEnum.QuestionClassifier, {
      classes: [
        { id: 'cls-a', name: 'Billing Question' },
        { id: 'cls-b', name: 'Technical Support' },
      ],
    })

    const classBranch = extractEdgeBranch(
      makeEdge('e-qc', 'qc-1', 't-1', 'cls-b'),
      classifier,
      titleMap,
      copy,
    )
    expect(classBranch).toMatchObject({
      shortLabel: 'Class 2',
      details: ['Class 2: Technical Support'],
      kind: 'classifier',
      order: 1,
    })
    expect(classBranch?.badge).toBeUndefined()

    const failBranch = extractEdgeBranch(
      makeEdge('e-fail', 'qc-1', 't-err', ErrorHandleTypeEnum.failBranch),
      classifier,
      titleMap,
      copy,
    )
    expect(failBranch).toMatchObject({
      shortLabel: 'On Failure',
      kind: 'failure',
      order: 999,
    })
  })

  it('extracts HumanInput action and timeout labels', () => {
    const humanInput = makeNode('hi-1', BlockEnum.HumanInput, {
      user_actions: [
        { id: 'approve', title: 'Approve', button_style: 'primary' },
        { id: 'reject', title: 'Reject', button_style: 'default' },
      ],
    })

    const actionBranch = extractEdgeBranch(
      makeEdge('e-hi-1', 'hi-1', 't-1', 'approve'),
      humanInput,
      titleMap,
      copy,
    )
    expect(actionBranch).toMatchObject({
      shortLabel: 'Approve',
      kind: 'action',
      order: 0,
    })

    const timeoutBranch = extractEdgeBranch(
      makeEdge('e-hi-2', 'hi-1', 't-2', HUMAN_INPUT_TIMEOUT_HANDLE),
      humanInput,
      titleMap,
      copy,
    )
    expect(timeoutBranch).toMatchObject({
      shortLabel: 'Timeout',
      kind: 'timeout',
    })
  })

  it('extracts AgentV2 output route labels', () => {
    const agent = makeNode('agent-1', BlockEnum.AgentV2, {
      agent_node_kind: 'dify_agent',
      version: '2',
      agent_output_routes: {
        enabled: true,
        routes: [
          { id: 'route-1', label: 'Escalation' },
          { id: 'route-2', label: 'Resolved' },
        ],
      },
    })

    const branch = extractEdgeBranch(
      makeEdge('e-ag', 'agent-1', 't-1', 'route-2'),
      agent,
      titleMap,
      copy,
    )
    expect(branch).toMatchObject({
      badge: 'R2',
      shortLabel: 'Resolved',
      kind: 'route',
      order: 1,
    })
  })
})
