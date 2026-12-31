import type { Node } from '../types'
import { Position } from 'reactflow'
import { NESTED_ELEMENT_Z_INDEX } from '../constants'
import { CUSTOM_ITERATION_START_NODE } from '../nodes/iteration-start/constants'
import { CUSTOM_LOOP_START_NODE } from '../nodes/loop-start/constants'
import { BlockEnum } from '../types'

export function getIterationStartNode(iterationId: string): Node {
  return {
    id: `${iterationId}start`,
    type: CUSTOM_ITERATION_START_NODE,
    data: {
      title: '',
      desc: '',
      type: BlockEnum.IterationStart,
      isInIteration: true,
    },
    position: {
      x: 24,
      y: 68,
    },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    parentId: iterationId,
    selectable: false,
    draggable: false,
  } as Node
}

export function getLoopStartNode(loopId: string): Node {
  return {
    id: `${loopId}start`,
    type: CUSTOM_LOOP_START_NODE,
    data: {
      title: '',
      desc: '',
      type: BlockEnum.LoopStart,
      isInLoop: true,
    },
    position: {
      x: 24,
      y: 68,
    },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    parentId: loopId,
    selectable: false,
    draggable: false,
  } as Node
}

export function getAgentLoopStartNode(agentLoopId: string): Node {
  return {
    id: `${agentLoopId}start`,
    type: CUSTOM_LOOP_START_NODE,
    data: {
      title: 'Agent Loop Start',
      desc: '',
      type: BlockEnum.AgentLoopStart,
      container_id: agentLoopId,
      isInLoop: true,
      loop_id: agentLoopId,
    },
    position: {
      x: 24,
      y: 148,
    },
    targetPosition: Position.Left,
    sourcePosition: Position.Right,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    parentId: agentLoopId,
    selectable: false,
    draggable: false,
  } as unknown as Node
}
