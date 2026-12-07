import type { ValueSelector, Var, VarType } from '../../../types'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
} from '@langgenius/dify-ui/popover'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useState } from 'react'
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
const AddVariablePopupWithPosition = ({ nodeId }: AddVariablePopupWithPositionProps) => {
  const [anchorElement, setAnchorElement] = useState<HTMLDivElement | null>(null)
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

  const handleDismiss = useCallback(() => {
    handleNodeDataUpdate({
      id: nodeId,
      data: {
        _showAddVariablePopup: false,
        _holdAddVariablePopup: false,
      },
    })
    setShowAssignVariablePopup(undefined)
  }, [handleNodeDataUpdate, nodeId, setShowAssignVariablePopup])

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

  return (
    <>
      {showAssignVariablePopup && (
        <div
          ref={setAnchorElement}
          className="pointer-events-none absolute"
          style={{
            left: showAssignVariablePopup.x,
            top: showAssignVariablePopup.y,
          }}
        />
      )}
      <Popover
        open={Boolean(showAssignVariablePopup)}
        modal={false}
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && details.reason !== 'focus-out') handleDismiss()
        }}
      >
        {anchorElement && (
          <PopoverPortal>
            <PopoverPositioner anchor={anchorElement} side="bottom" align="start" sideOffset={0}>
              <PopoverPopup initialFocus={false} finalFocus={false}>
                <AddVariablePopup
                  availableVars={availableVars}
                  keyboardTarget={canvasElement}
                  onSelect={handleAddVariable}
                />
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        )}
      </Popover>
    </>
  )
}

export default memo(AddVariablePopupWithPosition)
