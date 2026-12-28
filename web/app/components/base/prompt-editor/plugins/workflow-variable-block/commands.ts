import type { WorkflowVariableBlockType } from '../../types'
import { createCommand } from 'lexical'

export const WORKFLOW_VARIABLE_BLOCK_NODE_TYPE = 'workflow-variable-block'
export const INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND = createCommand<string[]>(
  'INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND',
)
export const DELETE_WORKFLOW_VARIABLE_BLOCK_COMMAND = createCommand<void>(
  'DELETE_WORKFLOW_VARIABLE_BLOCK_COMMAND',
)
export type UpdateWorkflowNodesMapPayload = {
  workflowNodesMap: NonNullable<WorkflowVariableBlockType['workflowNodesMap']>
  availableVariables: NonNullable<WorkflowVariableBlockType['variables']>
  getVarType?: WorkflowVariableBlockType['getVarType']
}
export const UPDATE_WORKFLOW_NODES_MAP = createCommand<UpdateWorkflowNodesMapPayload>(
  'UPDATE_WORKFLOW_NODES_MAP',
)
