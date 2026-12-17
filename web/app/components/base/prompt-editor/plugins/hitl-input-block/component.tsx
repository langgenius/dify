import type { WorkflowNodesMap } from '../../types'
import type { FormInputItem } from '@/app/components/workflow/nodes/human-input/types'
import type { Type } from '@/app/components/workflow/nodes/llm/types'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useSelectOrDelete } from '../../hooks'
import { DELETE_HITL_INPUT_BLOCK_COMMAND } from './commands'
import ComponentUi from './component-ui'

type HITLInputComponentProps = {
  nodeKey: string
  nodeId: string
  varName: string
  formInputs?: FormInputItem[]
  onChange: (inputs: FormInputItem[]) => void
  onRename: (payload: FormInputItem, oldName: string) => void
  onRemove: (varName: string) => void
  workflowNodesMap: WorkflowNodesMap
  environmentVariables?: Var[]
  conversationVariables?: Var[]
  ragVariables?: Var[]
  getVarType?: (payload: { nodeId: string; valueSelector: ValueSelector }) => Type
  readonly?: boolean
}

const EMPTY_FORM_INPUTS: FormInputItem[] = []
const EMPTY_WORKFLOW_NODES_MAP: WorkflowNodesMap = {}

const HITLInputComponent = ({
  nodeKey,
  nodeId,
  varName,
  formInputs = EMPTY_FORM_INPUTS,
  onChange,
  onRename,
  onRemove,
  workflowNodesMap = EMPTY_WORKFLOW_NODES_MAP,
  getVarType,
  environmentVariables,
  conversationVariables,
  ragVariables,
  readonly,
}: HITLInputComponentProps) => {
  const [ref] = useSelectOrDelete(nodeKey, DELETE_HITL_INPUT_BLOCK_COMMAND)
  const payload = formInputs.find((item) => item.output_variable_name === varName)
  const unavailableVariableNames = formInputs
    .map((item) => item.output_variable_name)
    .filter((name) => name !== varName)

  const handleChange = useCallback(
    (newPayload: FormInputItem) => {
      if (
        newPayload.output_variable_name !== varName &&
        unavailableVariableNames.includes(newPayload.output_variable_name)
      )
        return

      if (!payload) {
        onChange([...formInputs, newPayload])
        return
      }
      if (payload?.output_variable_name !== newPayload.output_variable_name) {
        onChange(
          produce(formInputs, (draft) => {
            draft.splice(
              draft.findIndex(
                (item) => item.output_variable_name === payload?.output_variable_name,
              ),
              1,
              newPayload,
            )
          }),
        )
        return
      }
      onChange(
        formInputs.map((item) => (item.output_variable_name === varName ? newPayload : item)),
      )
    },
    [formInputs, onChange, payload, unavailableVariableNames, varName],
  )

  return (
    <div ref={ref} className="w-full pt-3 pb-1">
      <ComponentUi
        nodeId={nodeId}
        varName={varName}
        formInput={payload}
        unavailableVariableNames={unavailableVariableNames}
        onChange={handleChange}
        onRename={onRename}
        onRemove={onRemove}
        workflowNodesMap={workflowNodesMap}
        getVarType={getVarType}
        environmentVariables={environmentVariables}
        conversationVariables={conversationVariables}
        ragVariables={ragVariables}
        readonly={readonly}
      />
    </div>
  )
}

export default HITLInputComponent
