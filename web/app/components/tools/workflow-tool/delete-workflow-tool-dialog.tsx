'use client'

import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import { AlertDialog, AlertDialogTrigger } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useMutation } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { DeleteToolDialogContent } from '../delete-tool-dialog-content'

type DeleteWorkflowToolDialogProps = {
  workflowToolId: string
  onDeleted: () => void
}

export function DeleteWorkflowToolDialog({
  workflowToolId,
  onDeleted,
}: DeleteWorkflowToolDialogProps) {
  const { t } = useTranslation(['common'])
  const actionsRef = useRef<AlertDialogActions>(null)
  const deletion = useMutation(
    consoleQuery.workspaces.current.toolProvider.workflow.delete.post.mutationOptions(),
  )

  return (
    <AlertDialog
      actionsRef={actionsRef}
      onOpenChange={(open, details) => {
        if (!open && deletion.isPending && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      <AlertDialogTrigger
        render={<Button variant="primary" tone="destructive" className="me-auto" />}
      >
        {t(($) => $['operation.delete'], { ns: 'common' })}
      </AlertDialogTrigger>
      <DeleteToolDialogContent
        isDeleting={deletion.isPending}
        onConfirm={() => {
          if (deletion.isPending) return
          deletion.mutate(
            { body: { workflow_tool_id: workflowToolId } },
            {
              onSuccess: () => {
                actionsRef.current?.close()
                onDeleted()
              },
            },
          )
        }}
      />
    </AlertDialog>
  )
}
