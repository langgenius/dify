'use client'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useState } from 'react'
import MCPDetailContent from './content'

type Props = {
  detail?: ToolWithProvider
  onUpdate: () => void
  onEdit: (providerID: string) => void
  onDelete: (providerID: string) => void
  onHide: () => void
  isTriggerAuthorize: boolean
  onFirstCreate: () => void
}

const MCPDetailPanel = ({
  detail,
  onUpdate,
  onEdit,
  onDelete,
  onHide,
  isTriggerAuthorize,
  onFirstCreate,
}: Props) => {
  const [shownDetail, setShownDetail] = useState(detail)
  if (detail && detail !== shownDetail) setShownDetail(detail)

  return (
    <Sheet
      open={!!detail}
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setShownDetail(undefined)
      }}
    >
      <SheetContent className="w-100">
        {shownDetail && (
          <MCPDetailContent
            detail={shownDetail}
            onUpdate={onUpdate}
            onEdit={onEdit}
            onDelete={onDelete}
            isTriggerAuthorize={isTriggerAuthorize}
            onFirstCreate={onFirstCreate}
          />
        )}
      </SheetContent>
    </Sheet>
  )
}

export default MCPDetailPanel
