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
import { useWorkflowGraph } from '../../../hooks/use-workflow'
import { useWorkflowVariables } from '../../../hooks/use-workflow-variables'
import { useStore } from '../../../store/workflow'
import { useVariableAssigner } from '../../variable-assigner/hooks'
import { filterVar } from '../../variable-assigner/utils'
import AddVariablePopup from './add-variable-popup'

type AddVariablePopupWithPositionProps = {
  nodeId: string
}
const AddVariablePopupWithPosition = ({ nodeId }: AddVariablePopupWithPositionProps) => {
  const [anchorElement, setAnchorElement] = useState<HTMLDivElement | null>(null)
  const canvasElement = useReactFlowStore((state) => state.domNode)
  const showAssignVariablePopup = useStore((s) => s.showAssignVariablePopup)
  const setShowAssignVariablePopup = useStore((s) => s.setShowAssignVariablePopup)
  const [retainedPopup, setRetainedPopup] = useState(() => showAssignVariablePopup)
  const { handleNodeDataUpdate } = useNodeDataUpdate()
  const { handleAddVariableInAddVariablePopupWithPosition } = useVariableAssigner()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { getBeforeNodesInSameBranch } = useWorkflowGraph()
  const { getNodeAvailableVars } = useWorkflowVariables()

  if (showAssignVariablePopup && showAssignVariablePopup !== retainedPopup) {
    setRetainedPopup(showAssignVariablePopup)
  }

  const activePopup = showAssignVariablePopup ?? retainedPopup

  const outputType = useMemo(() => {
    if (!activePopup) return ''

    const groupEnabled = activePopup.variableAssignerNodeData.advanced_settings?.group_enabled

    if (!groupEnabled) return activePopup.variableAssignerNodeData.output_type

    const group = activePopup.variableAssignerNodeData.advanced_settings?.groups.find(
      (group) => group.groupId === activePopup.variableAssignerNodeHandleId,
    )
    return group?.output_type || ''
  }, [activePopup])
  const availableVars = useMemo(() => {
    if (!activePopup) return []

    return getNodeAvailableVars({
      parentNode: activePopup.parentNode,
      beforeNodes: [
        ...getBeforeNodesInSameBranch(activePopup.nodeId),
        {
          id: activePopup.nodeId,
          data: activePopup.nodeData,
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
  }, [activePopup, getNodeAvailableVars, getBeforeNodesInSameBranch, isChatflow, outputType])

  const handleDismiss = useCallback(() => {
    handleNodeDataUpdate({
      id: nodeId,
      data: {
        _holdAddVariablePopup: false,
      },
    })
    setShowAssignVariablePopup(undefined)
  }, [handleNodeDataUpdate, nodeId, setShowAssignVariablePopup])

  const handleCloseComplete = useCallback(() => {
    setRetainedPopup(undefined)
    handleNodeDataUpdate({
      id: nodeId,
      data: {
        _showAddVariablePopup: false,
        _holdAddVariablePopup: false,
      },
    })
  }, [handleNodeDataUpdate, nodeId])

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
      {activePopup && (
        <div
          ref={setAnchorElement}
          className="pointer-events-none absolute"
          style={{
            left: activePopup.x,
            top: activePopup.y,
          }}
        />
      )}
      <Popover
        open={Boolean(showAssignVariablePopup)}
        modal={false}
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && details.reason !== 'focus-out') handleDismiss()
        }}
        onOpenChangeComplete={(nextOpen) => {
          if (!nextOpen) handleCloseComplete()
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
