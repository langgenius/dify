import type { ContextMenuActions } from '@langgenius/dify-ui/context-menu'
import type { ComponentProps, ReactNode } from 'react'
import { ContextMenu, ContextMenuTrigger } from '@langgenius/dify-ui/context-menu'
import { useRef } from 'react'
import { EdgeContextmenu } from './edge-contextmenu'
import { NodeContextmenu } from './node-contextmenu'
import { PanelContextmenu } from './panel-contextmenu'
import { SelectionContextmenu } from './selection-contextmenu'
import { useWorkflowStore } from './store/workflow'

type WorkflowContextmenuProps = {
  children: ReactNode
} & Pick<ComponentProps<typeof PanelContextmenu>, 'onExportDSL' | 'onImportDSL'>

export function WorkflowContextmenu({
  children,
  onExportDSL,
  onImportDSL,
}: WorkflowContextmenuProps) {
  const workflowStore = useWorkflowStore()
  const actionsRef = useRef<ContextMenuActions | null>(null)

  const clearContextMenuTarget = () => {
    workflowStore.setState({ contextMenuTarget: undefined })
  }

  const closeContextMenu = () => {
    actionsRef.current?.close()
  }

  return (
    <ContextMenu
      actionsRef={actionsRef}
      onOpenChangeComplete={(open) => {
        if (!open) clearContextMenuTarget()
      }}
    >
      <ContextMenuTrigger render={<div className="h-full w-full" />}>{children}</ContextMenuTrigger>
      <PanelContextmenu
        onClose={closeContextMenu}
        onExportDSL={onExportDSL}
        onImportDSL={onImportDSL}
      />
      <NodeContextmenu onClose={closeContextMenu} />
      <EdgeContextmenu onClose={closeContextMenu} />
      <SelectionContextmenu onClose={closeContextMenu} />
    </ContextMenu>
  )
}
