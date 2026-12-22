'use client'
import type { SheetContentProps } from '@langgenius/dify-ui/sheet'
import type { DeleteMCPDialogPayload } from '../delete-mcp-dialog-content'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useIsMutating } from '@tanstack/react-query'
import { useState } from 'react'
import { consoleQuery } from '@/service/console'
import MCPDetailContent from './content'

type Props = Pick<SheetContentProps, 'finalFocus'> & {
  detail?: ToolWithProvider
  onUpdate: () => void
  onEdit: (providerID: string) => void
  onDeleted: (deleted: DeleteMCPDialogPayload) => void
  getAdjacentCards: (providerID: string) => HTMLElement[]
  onHide: () => void
  isTriggerAuthorize: boolean
  onFirstCreate: () => void
}

const MCPDetailPanel = ({
  detail,
  onUpdate,
  onEdit,
  onDeleted,
  getAdjacentCards,
  finalFocus,
  onHide,
  isTriggerAuthorize,
  onFirstCreate,
}: Props) => {
  const [shownDetail, setShownDetail] = useState(detail)
  if (detail && detail !== shownDetail) setShownDetail(detail)
  // The list drops the provider before its deletion settles; the confirmation inside must outlive that.
  const isDeleting =
    useIsMutating({
      mutationKey: consoleQuery.workspaces.current.toolProvider.mcp.delete.mutationKey(),
      exact: true,
    }) > 0

  return (
    <Sheet
      open={!!detail || (isDeleting && !!shownDetail)}
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setShownDetail(undefined)
      }}
    >
      <SheetContent className="w-100" finalFocus={finalFocus}>
        {shownDetail && (
          <MCPDetailContent
            detail={shownDetail}
            onUpdate={onUpdate}
            onEdit={onEdit}
            onDeleted={onDeleted}
            getAdjacentCards={getAdjacentCards}
            isTriggerAuthorize={isTriggerAuthorize}
            onFirstCreate={onFirstCreate}
          />
        )}
      </SheetContent>
    </Sheet>
  )
}

export default MCPDetailPanel
