import type { WorkflowVariableBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR, SKIP_DOM_SELECTION_TAG } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import {
  DELETE_WORKFLOW_VARIABLE_BLOCK_COMMAND,
  INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND,
  UPDATE_WORKFLOW_NODES_MAP,
} from './commands'
import { $createWorkflowVariableBlockNode, WorkflowVariableBlockNode } from './node'

const EMPTY_WORKFLOW_NODES_MAP: NonNullable<WorkflowVariableBlockType['workflowNodesMap']> = {}

const WorkflowVariableBlock = memo(
  ({
    workflowNodesMap = EMPTY_WORKFLOW_NODES_MAP,
    variables: workflowAvailableVariables,
    onInsert,
    onDelete,
    getVarType,
  }: WorkflowVariableBlockType) => {
    const [editor] = useLexicalComposerContext()

    useEffect(() => {
      // Synchronizing reference metadata must not steal focus from an open configuration form.
      editor.update(
        () => {
          editor.dispatchCommand(UPDATE_WORKFLOW_NODES_MAP, {
            workflowNodesMap: workflowNodesMap || {},
            availableVariables: workflowAvailableVariables || [],
            getVarType,
          })
        },
        { tag: SKIP_DOM_SELECTION_TAG },
      )
    }, [editor, workflowNodesMap, workflowAvailableVariables, getVarType])

    useEffect(() => {
      if (!editor.hasNodes([WorkflowVariableBlockNode]))
        throw new Error(
          'WorkflowVariableBlockPlugin: WorkflowVariableBlock not registered on editor',
        )

      return mergeRegister(
        editor.registerCommand(
          INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND,
          (variables: string[]) => {
            const workflowVariableBlockNode = $createWorkflowVariableBlockNode(
              variables,
              workflowNodesMap,
              getVarType,
              workflowAvailableVariables || [],
            )

            $insertInlineBlockNode(workflowVariableBlockNode)
            if (onInsert) onInsert()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
        editor.registerCommand(
          DELETE_WORKFLOW_VARIABLE_BLOCK_COMMAND,
          () => {
            if (onDelete) onDelete()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
      )
    }, [editor, onInsert, onDelete, workflowNodesMap, getVarType, workflowAvailableVariables])

    return null
  },
)
WorkflowVariableBlock.displayName = 'WorkflowVariableBlock'

export { WorkflowVariableBlock }
