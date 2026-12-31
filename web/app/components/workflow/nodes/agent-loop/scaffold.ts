import type { Edge, ModelConfig, Node } from '@/app/components/workflow/types'
import { Position } from 'reactflow'
import { CUSTOM_EDGE, CUSTOM_NODE, NESTED_ELEMENT_Z_INDEX } from '@/app/components/workflow/constants'
import { CUSTOM_LOOP_START_NODE } from '@/app/components/workflow/nodes/loop-start/constants'
import { CUSTOM_SIMPLE_NODE } from '@/app/components/workflow/simple-node/constants'
import { BlockEnum, PromptRole, VarType } from '@/app/components/workflow/types'

export type AgentLoopScaffoldResult = {
  startNodeId: string
  childNodes: Node[]
  childEdges: Edge[]
  childrenMeta: { nodeId: string; nodeType: BlockEnum }[]
  width: number
  height: number
}

type ScaffoldOptions = {
  agentLoopId: string
  isChatflow?: boolean
  defaultModel?: ModelConfig
}

const FALLBACK_MODEL: ModelConfig = {
  provider: '',
  name: '',
  mode: 'chat',
  completion_params: {},
}

function makeInnerEdge(
  agentLoopId: string,
  source: string,
  sourceHandle: string,
  sourceType: BlockEnum,
  target: string,
  targetType: BlockEnum,
): Edge {
  return {
    id: `${source}-${sourceHandle}-${target}-target`,
    type: CUSTOM_EDGE,
    source,
    sourceHandle,
    target,
    targetHandle: 'target',
    zIndex: NESTED_ELEMENT_Z_INDEX,
    data: {
      sourceType,
      targetType,
      isInLoop: true,
      loop_id: agentLoopId,
    },
  } as Edge
}

/**
 * Materialize an editable, ready-to-run default ReAct subgraph inside an AgentLoop container.
 *
 * Workflow mode:
 *   AgentLoopStart -> LLM (agent_context) -> If/Else (has_tool_calls)
 *                                              ├─ true  -> IntentExecutor (auto_append)
 *                                              └─ false -> AgentLoopEnd
 *
 * Chatflow mode additionally splices an Answer node before AgentLoopEnd.
 */
export function createDefaultAgentLoopScaffold({
  agentLoopId,
  isChatflow = false,
  defaultModel,
}: ScaffoldOptions): AgentLoopScaffoldResult {
  const startId = `${agentLoopId}_start`
  const llmId = `${agentLoopId}_llm`
  const ifElseId = `${agentLoopId}_check_tools`
  const execId = `${agentLoopId}_intent_exec`
  const answerId = `${agentLoopId}_answer`
  const endId = `${agentLoopId}_end`

  const startNode = {
    id: startId,
    type: CUSTOM_LOOP_START_NODE,
    parentId: agentLoopId,
    extent: 'parent',
    position: { x: 24, y: 148 },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    selectable: false,
    draggable: false,
    data: {
      type: BlockEnum.AgentLoopStart,
      title: 'Agent Loop Start',
      desc: '',
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
      _connectedSourceHandleIds: ['source'],
      _connectedTargetHandleIds: [],
    },
  } as unknown as Node

  const llmNode = {
    id: llmId,
    type: CUSTOM_NODE,
    parentId: agentLoopId,
    extent: 'parent',
    position: { x: 108, y: 100 },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    data: {
      type: BlockEnum.LLM,
      title: 'Agent LLM',
      desc: 'Reasoning & tool selection using enclosing Agent Loop context',
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
      model: defaultModel ?? FALLBACK_MODEL,
      prompt_template: [
        {
          id: `${llmId}_user`,
          role: PromptRole.user,
          text: isChatflow ? '{{#sys.query#}}' : '',
        },
      ],
      context: { enabled: false, variable_selector: [] },
      vision: { enabled: false },
      use_loop_context: true,
      use_loop_tools: true,
      _connectedSourceHandleIds: ['source'],
      _connectedTargetHandleIds: ['target'],
    },
  } as unknown as Node

  const ifElseNode = {
    id: ifElseId,
    type: CUSTOM_NODE,
    parentId: agentLoopId,
    extent: 'parent',
    position: { x: 396, y: 100 },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    data: {
      type: BlockEnum.IfElse,
      title: 'Has Tool Calls?',
      desc: '',
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
      _targetBranches: [
        { id: 'has_tools', name: 'IF' },
        { id: 'false', name: 'ELSE' },
      ],
      cases: [
        {
          case_id: 'has_tools',
          logical_operator: 'and',
          conditions: [
            {
              id: `${ifElseId}_cond_1`,
              variable_selector: [llmId, 'has_tool_calls'],
              comparison_operator: 'is',
              varType: VarType.boolean,
              value: true,
            },
          ],
        },
      ],
      _connectedSourceHandleIds: ['has_tools', 'false'],
      _connectedTargetHandleIds: ['target'],
    },
  } as unknown as Node

  const intentExecNode = {
    id: execId,
    type: CUSTOM_NODE,
    parentId: agentLoopId,
    extent: 'parent',
    position: { x: 688, y: 80 },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    data: {
      type: BlockEnum.IntentExecutor,
      title: 'Execute Tools',
      desc: 'Validate & execute LLM tool calls and append results to context',
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
      tool_calls_selector: [llmId, 'tool_calls'],
      use_enclosing_toolset: true,
      tools: [],
      execution_mode: 'execute',
      rejection_reason_template: 'Tool execution was rejected by user.',
      error_policy: 'return_to_model',
      max_output_chars: 16000,
      auto_append_context: true,
      _connectedSourceHandleIds: [],
      _connectedTargetHandleIds: ['target'],
    },
  } as unknown as Node

  const endNode = {
    id: endId,
    type: CUSTOM_SIMPLE_NODE,
    parentId: agentLoopId,
    extent: 'parent',
    position: { x: isChatflow ? 980 : 688, y: isChatflow ? 316 : 312 },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    data: {
      type: BlockEnum.AgentLoopEnd,
      title: 'Exit Agent Loop',
      desc: '',
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
      _connectedSourceHandleIds: [],
      _connectedTargetHandleIds: ['target'],
    },
  } as unknown as Node

  const childNodes: Node[] = [startNode, llmNode, ifElseNode, intentExecNode]
  const childEdges: Edge[] = [
    makeInnerEdge(agentLoopId, startId, 'source', BlockEnum.AgentLoopStart, llmId, BlockEnum.LLM),
    makeInnerEdge(agentLoopId, llmId, 'source', BlockEnum.LLM, ifElseId, BlockEnum.IfElse),
    makeInnerEdge(
      agentLoopId,
      ifElseId,
      'has_tools',
      BlockEnum.IfElse,
      execId,
      BlockEnum.IntentExecutor,
    ),
  ]

  if (isChatflow) {
    const answerNode = {
      id: answerId,
      type: CUSTOM_NODE,
      parentId: agentLoopId,
      extent: 'parent',
      position: { x: 688, y: 304 },
      targetPosition: Position.Left,
      sourcePosition: Position.Right,
      zIndex: NESTED_ELEMENT_Z_INDEX,
      data: {
        type: BlockEnum.Answer,
        title: 'Answer',
        desc: '',
        container_id: agentLoopId,
        isInLoop: true,
        loop_id: agentLoopId,
        answer: `{{#${llmId}.text#}}`,
        variables: [],
        _connectedSourceHandleIds: ['source'],
        _connectedTargetHandleIds: ['target'],
      },
    } as unknown as Node
    childNodes.push(answerNode)
    childEdges.push(
      makeInnerEdge(agentLoopId, ifElseId, 'false', BlockEnum.IfElse, answerId, BlockEnum.Answer),
      makeInnerEdge(
        agentLoopId,
        answerId,
        'source',
        BlockEnum.Answer,
        endId,
        BlockEnum.AgentLoopEnd,
      ),
    )
  } else {
    childEdges.push(
      makeInnerEdge(
        agentLoopId,
        ifElseId,
        'false',
        BlockEnum.IfElse,
        endId,
        BlockEnum.AgentLoopEnd,
      ),
    )
  }

  childNodes.push(endNode)

  return {
    startNodeId: startId,
    childNodes,
    childEdges,
    childrenMeta: childNodes.map((n) => ({ nodeId: n.id, nodeType: n.data.type })),
    width: isChatflow ? 1240 : 980,
    height: isChatflow ? 440 : 420,
  }
}
