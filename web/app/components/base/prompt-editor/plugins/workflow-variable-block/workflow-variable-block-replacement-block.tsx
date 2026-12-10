import type { TextNode } from 'lexical'
import type { WorkflowVariableBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { $addUpdateTag, $applyNodeReplacement, SKIP_DOM_SELECTION_TAG } from 'lexical'
import { memo, useCallback, useEffect } from 'react'
import { VAR_REGEX as REGEX, resetReg } from '@/config'
import { decoratorTransform } from '../../utils'
import { CustomTextNode } from '../custom-text/node'
import { $createWorkflowVariableBlockNode, WorkflowVariableBlockNode } from './node'

const EMPTY_WORKFLOW_NODES_MAP: NonNullable<WorkflowVariableBlockType['workflowNodesMap']> = {}

const WorkflowVariableBlockReplacementBlock = ({
  workflowNodesMap = EMPTY_WORKFLOW_NODES_MAP,
  getVarType,
  onInsert,
  variables,
}: WorkflowVariableBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([WorkflowVariableBlockNode]))
      throw new Error(
        'WorkflowVariableBlockNodePlugin: WorkflowVariableBlockNode not registered on editor',
      )
  }, [editor])

  const createWorkflowVariableBlockNode = useCallback(
    (textNode: TextNode): WorkflowVariableBlockNode => {
      if (onInsert) onInsert()

      const nodePathString = textNode.getTextContent().slice(3, -3)
      return $applyNodeReplacement(
        $createWorkflowVariableBlockNode(
          nodePathString.split('.'),
          workflowNodesMap,
          getVarType,
          variables || [],
        ),
      )
    },
    [onInsert, workflowNodesMap, getVarType, variables],
  )

  const getMatch = useCallback((text: string) => {
    const matchArr = REGEX.exec(text)

    if (matchArr === null) return null

    const startOffset = matchArr.index
    const endOffset = startOffset + matchArr[0].length
    return {
      end: endOffset,
      start: startOffset,
    }
  }, [])

  const transformListener = useCallback(
    (textNode: CustomTextNode) => {
      resetReg()
      return decoratorTransform(textNode, getMatch, createWorkflowVariableBlockNode)
    },
    [createWorkflowVariableBlockNode, getMatch],
  )

  useEffect(() => {
    resetReg()
    const unregister = mergeRegister(
      editor.registerNodeTransform(CustomTextNode, transformListener),
    )
    // Registering a transform dirties existing text; refreshing variable metadata must preserve focus.
    editor.update(() => $addUpdateTag(SKIP_DOM_SELECTION_TAG))
    return unregister
  }, [editor, transformListener])

  return null
}

export default memo(WorkflowVariableBlockReplacementBlock)
