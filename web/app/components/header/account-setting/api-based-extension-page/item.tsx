import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ComponentProps } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation } from '@tanstack/react-query'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'

function ItemFrame({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      {...props}
      className={cn(
        'mb-2 flex items-center rounded-xl border-[0.5px] border-transparent bg-components-input-bg-normal px-4 py-2',
        className,
      )}
    />
  )
}

export function ItemSkeleton() {
  return (
    <ItemFrame>
      <div className="min-w-0 grow">
        <SkeletonText className="mb-0.5 w-32 text-[13px]" />
        <SkeletonText className="w-64 text-xs" />
      </div>
    </ItemFrame>
  )
}

type ItemProps = {
  apiBasedExtension: ApiBasedExtensionResponse
  canManage: boolean
  dialogHandle: DialogHandle<ApiBasedExtensionResponse | undefined>
}
export function Item({ apiBasedExtension, canManage, dialogHandle }: ItemProps) {
  const { t } = useTranslation(['common'])
  const nameId = useId()
  const editLabelId = useId()
  const deleteLabelId = useId()
  const actionsRef = useRef<AlertDialogActions>(null)
  const deleteApiBasedExtensionMutation = useMutation(
    consoleQuery.apiBasedExtension.byId.delete.mutationOptions(),
  )

  const handleDeleteApiBasedExtension = () => {
    if (!canManage) return

    deleteApiBasedExtensionMutation.mutate(
      {
        params: {
          id: apiBasedExtension.id,
        },
      },
      {
        onSuccess: () => actionsRef.current?.close(),
      },
    )
  }

  return (
    <ItemFrame className="group focus-within:border-components-input-border-active focus-within:shadow-xs hover:border-components-input-border-active hover:shadow-xs">
      <div className="min-w-0 grow">
        <div id={nameId} className="mb-0.5 text-[13px] font-medium text-text-secondary">
          {apiBasedExtension.name}
        </div>
        <div className="truncate text-xs text-text-tertiary">{apiBasedExtension.api_endpoint}</div>
      </div>
      <div className="pointer-events-none flex shrink-0 items-center gap-1 opacity-0 transition-opacity group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100">
        <DialogTrigger
          handle={dialogHandle}
          payload={apiBasedExtension}
          aria-labelledby={`${editLabelId} ${nameId}`}
          disabled={!canManage}
          render={<Button />}
        >
          <span className="i-ri-edit-line size-4" aria-hidden="true" />
          <span id={editLabelId}>{t(($) => $['operation.edit'], { ns: 'common' })}</span>
        </DialogTrigger>
        <AlertDialog actionsRef={actionsRef}>
          <AlertDialogTrigger
            aria-labelledby={`${deleteLabelId} ${nameId}`}
            disabled={!canManage}
            render={<Button />}
          >
            <span className="i-ri-delete-bin-line size-4" aria-hidden="true" />
            <span id={deleteLabelId}>{t(($) => $['operation.delete'], { ns: 'common' })}</span>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {`${t(($) => $['operation.delete'], { ns: 'common' })} \u201C${apiBasedExtension.name}\u201D?`}
              </AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                disabled={!canManage || deleteApiBasedExtensionMutation.isPending}
                onClick={handleDeleteApiBasedExtension}
              >
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </ItemFrame>
  )
}
