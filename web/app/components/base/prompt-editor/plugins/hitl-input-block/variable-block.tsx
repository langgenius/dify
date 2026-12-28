import type { WorkflowNodesMap } from '../../types'
import type { UpdateWorkflowNodesMapPayload } from '../workflow-variable-block/commands'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import {
  PreviewCard,
  PreviewCardPopup,
  PreviewCardPortal,
  PreviewCardPositioner,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import VarFullPathPanel from '@/app/components/workflow/nodes/_base/components/variable/var-full-path-panel'
import {
  isConversationVar,
  isENV,
  isGlobalVar,
  isRagVariableVar,
  isSystemVar,
} from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import VariableLabelInEditor from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-label-in-editor'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import { isExceptionVariable } from '@/app/components/workflow/utils/variable'
import { hasRegisteredNodeType } from '../../utils'
import { UPDATE_WORKFLOW_NODES_MAP } from '../workflow-variable-block/commands'
import { HITL_INPUT_NODE_TYPE } from './commands'

type HITLInputVariableBlockComponentProps = {
  variables: string[]
  workflowNodesMap: WorkflowNodesMap
  environmentVariables?: Var[]
  conversationVariables?: Var[]
  ragVariables?: Var[]
  getVarType?: (payload: { nodeId: string; valueSelector: ValueSelector }) => Type
}

const HITLInputVariableBlockComponent = ({
  variables,
  workflowNodesMap = {},
  getVarType,
  environmentVariables,
  conversationVariables,
  ragVariables,
}: HITLInputVariableBlockComponentProps) => {
  const { t } = useTranslation(['workflow'])
  const [editor] = useLexicalComposerContext()
  const variablesLength = variables.length
  const isRagVar = isRagVariableVar(variables)
  const isShowAPart = variablesLength > 2 && !isRagVar
  const varName = (() => {
    const isSystem = isSystemVar(variables)
    const varName = variables[variablesLength - 1]
    return `${isSystem ? 'sys.' : ''}${varName}`
  })()
  const [localWorkflowNodesMap, setLocalWorkflowNodesMap] =
    useState<WorkflowNodesMap>(workflowNodesMap)
  // Lexical keeps the resolver the block was created with, which reads the graph of that moment.
  const [localGetVarType, setLocalGetVarType] = useState(() => getVarType)
  const node = localWorkflowNodesMap[variables[isRagVar ? 1 : 0]!]

  const isException = isExceptionVariable(varName, node?.type)
  const variableValid = useMemo(() => {
    let variableValid = true
    const isEnv = isENV(variables)
    const isChatVar = isConversationVar(variables)
    const isGlobal = isGlobalVar(variables)
    if (isGlobal) return true

    if (isEnv) {
      if (environmentVariables)
        variableValid = environmentVariables.some(
          (v) => v.variable === `${variables?.[0] ?? ''}.${variables?.[1] ?? ''}`,
        )
    } else if (isChatVar) {
      if (conversationVariables)
        variableValid = conversationVariables.some(
          (v) => v.variable === `${variables?.[0] ?? ''}.${variables?.[1] ?? ''}`,
        )
    } else if (isRagVar) {
      if (ragVariables)
        variableValid = ragVariables.some(
          (v) =>
            v.variable ===
            `${variables?.[0] ?? ''}.${variables?.[1] ?? ''}.${variables?.[2] ?? ''}`,
        )
    } else {
      variableValid = !!node
    }
    return variableValid
  }, [variables, node, environmentVariables, conversationVariables, isRagVar, ragVariables])

  useEffect(() => {
    if (!hasRegisteredNodeType(editor, HITL_INPUT_NODE_TYPE))
      throw new Error('HITLInputNodePlugin: HITLInputNode not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        UPDATE_WORKFLOW_NODES_MAP,
        (payload: UpdateWorkflowNodesMapPayload) => {
          setLocalWorkflowNodesMap(payload.workflowNodesMap)
          const { getVarType } = payload
          if (getVarType) setLocalGetVarType(() => getVarType)
          // Every rendered variable block must receive this broadcast update.
          return false
        },
        COMMAND_PRIORITY_EDITOR,
      ),
    )
  }, [editor])

  const Item = (
    <VariableLabelInEditor
      nodeType={node?.type}
      nodeTitle={node?.title}
      variables={variables}
      isExceptionVariable={isException}
      errorMsg={
        !variableValid ? t(($) => $['errorMsg.invalidVariable'], { ns: 'workflow' }) : undefined
      }
      notShowFullPath={isShowAPart}
    />
  )

  if (!node || !isShowAPart) return Item

  return (
    <PreviewCard>
      <PreviewCardTrigger render={<span className="inline-flex">{Item}</span>} />
      <PreviewCardPortal>
        <PreviewCardPositioner>
          <PreviewCardPopup>
            <VarFullPathPanel
              nodeName={node.title}
              path={variables.slice(1)}
              varType={
                localGetVarType
                  ? localGetVarType({
                      nodeId: variables[0]!,
                      valueSelector: variables,
                    })
                  : Type.string
              }
              nodeType={node?.type}
            />
          </PreviewCardPopup>
        </PreviewCardPositioner>
      </PreviewCardPortal>
    </PreviewCard>
  )
}

export default memo(HITLInputVariableBlockComponent)
