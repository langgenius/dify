import type { ValueSelector, Var, VarType } from '../../../types'
import { useClickAway } from 'ahooks'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useRef } from 'react'
import { useStore as useReactFlowStore } from 'reactflow'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useNodeDataUpdate } from '../../../hooks/use-node-data-update'
import { useWorkflow } from '../../../hooks/use-workflow'
import { useWorkflowVariables } from '../../../hooks/use-workflow-variables'
import { useStore } from '../../../store/workflow'
import { useVariableAssigner } from '../../variable-assigner/hooks'
import { filterVar } from '../../variable-assigner/utils'
import AddVariablePopup from './add-variable-popup'

type AddVariablePopupWithPositionProps = {
  nodeId: string
  nodeData: any
}
const AddVariablePopupWithPosition = ({ nodeId, nodeData }: AddVariablePopupWithPositionProps) => {
  const ref = useRef<HTMLDivElement>(null)
  const canvasElement = useReactFlowStore((state) => state.domNode)
  const showAssignVariablePopup = useStore((s) => s.showAssignVariablePopup)
  const setShowAssignVariablePopup = useStore((s) => s.setShowAssignVariablePopup)
  const { handleNodeDataUpdate } = useNodeDataUpdate()
  const { handleAddVariableInAddVariablePopupWithPosition } = useVariableAssigner()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { getBeforeNodesInSameBranch } = useWorkflow()
  const { getNodeAvailableVars } = useWorkflowVariables()

  const outputType = useMemo(() => {
    if (!showAssignVariablePopup) return ''

    const groupEnabled =
      showAssignVariablePopup.variableAssignerNodeData.advanced_settings?.group_enabled

    if (!groupEnabled) return showAssignVariablePopup.variableAssignerNodeData.output_type

    const group = showAssignVariablePopup.variableAssignerNodeData.advanced_settings?.groups.find(
      (group) => group.groupId === showAssignVariablePopup.variableAssignerNodeHandleId,
    )
    return group?.output_type || ''
  }, [showAssignVariablePopup])
  const availableVars = useMemo(() => {
    if (!showAssignVariablePopup) return []

    return getNodeAvailableVars({
      parentNode: showAssignVariablePopup.parentNode,
      beforeNodes: [
        ...getBeforeNodesInSameBranch(showAssignVariablePopup.nodeId),
        {
          id: showAssignVariablePopup.nodeId,
          data: showAssignVariablePopup.nodeData,
        } as any,
      ],
      hideEnv: true,
      hideChatVar: !isChatflow,
      isChatflow,
      filterVar: filterVar(outputType as VarType),
    })
      .map((node) => ({
        ...node,
        vars: node.isStartNode
          ? node.vars.filter((v) => !v.variable.startsWith('sys.'))
          : node.vars,
      }))
      .filter((item) => item.vars.length > 0)
  }, [
    showAssignVariablePopup,
    getNodeAvailableVars,
    getBeforeNodesInSameBranch,
    isChatflow,
    outputType,
  ])

  useClickAway(() => {
    if (nodeData._holdAddVariablePopup) {
      handleNodeDataUpdate({
        id: nodeId,
        data: {
          _holdAddVariablePopup: false,
        },
      })
    } else {
      handleNodeDataUpdate({
        id: nodeId,
        data: {
          _showAddVariablePopup: false,
        },
      })
      setShowAssignVariablePopup(undefined)
    }
  }, ref)

  const handleAddVariable = useCallback(
    (value: ValueSelector, varDetail: Var) => {
      if (showAssignVariablePopup) {
        handleAddVariableInAddVariablePopupWithPosition(
          showAssignVariablePopup.nodeId,
          showAssignVariablePopup.variableAssignerNodeId,
          showAssignVariablePopup.variableAssignerNodeHandleId,
          value,
          varDetail,
        )
      }
    },
    [showAssignVariablePopup, handleAddVariableInAddVariablePopupWithPosition],
  )

  if (!showAssignVariablePopup) return null

  return (
    <div
      className="absolute z-10"
      style={{
        left: showAssignVariablePopup.x,
        top: showAssignVariablePopup.y,
      }}
      ref={ref}
    >
      <AddVariablePopup
        availableVars={availableVars}
        keyboardTarget={canvasElement}
        onSelect={handleAddVariable}
      />
    </div>
  )
}

export default memo(AddVariablePopupWithPosition)
