'use client'

import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useAtom } from 'jotai'
import { documentTaskDrawerOpenAtom } from './state/workflow'
import { DocumentPermissionRecoveryNotice, DocumentTaskNotices } from './status'
import { DocumentDetailTasksDrawerContent } from './tasks/drawer'

export function DocumentTasksSurface() {
  const [open, setOpen] = useAtom(documentTaskDrawerOpenAtom)

  return (
    <>
      <DocumentTaskNotices onViewTasks={() => setOpen(true)} />
      <DocumentPermissionRecoveryNotice />
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="w-110">
          <DocumentDetailTasksDrawerContent />
        </SheetContent>
      </Sheet>
    </>
  )
}
