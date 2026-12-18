'use client'
import type { TagResponse as Tag, TagType } from '@dify/contracts/api/console/tags/types.gen'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { hasPermission } from '@/utils/permission'
import { getTagManagePermissionKey } from './permissions'
import { TagItemEditor } from './tag-item-editor'
import { TagNameForm } from './tag-name-form'

type TagManagementDialogProps = {
  type: TagType
  show: boolean
  onClose: () => void
  onTagsChange?: () => void
}
export const TagManagementDialog = ({
  show,
  type,
  onClose,
  onTagsChange,
}: TagManagementDialogProps) => {
  return (
    <Dialog open={show} onOpenChange={(open) => !open && onClose()}>
      <TagManagementDialogContent type={type} onTagsChange={onTagsChange} />
    </Dialog>
  )
}

export function TagManagementDialogContent({
  type,
  onTagsChange,
}: Pick<TagManagementDialogProps, 'type' | 'onTagsChange'>) {
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManageTags = hasPermission(workspacePermissionKeys, getTagManagePermissionKey(type))
  if (!canManageTags) return null
  return (
    <DialogContent className="w-150">
      <TagManagementSession type={type} onTagsChange={onTagsChange} />
    </DialogContent>
  )
}

type DeleteTagPayload = {
  tag: Tag
  adjacentFocusTargets: HTMLElement[]
  fallbackFocus: { current: HTMLElement | null }
}

function TagManagementSession({
  type,
  onTagsChange,
}: Pick<TagManagementDialogProps, 'type' | 'onTagsChange'>) {
  const { t } = useTranslation(['common'])
  const bodyRef = useRef<HTMLDivElement>(null)
  const [deleteTagHandle] = useState(() => createAlertDialogHandle<DeleteTagPayload>())
  const { data: tagList = [] } = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: {
        query: {
          type,
        },
      },
    }),
  )
  const createTagMutation = useMutation(
    consoleQuery.tags.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deleteTagMutation = useMutation(
    consoleQuery.tags.byTagId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const deleteTag = (tagId: string, options?: { onSuccess?: () => void }) => {
    if (deleteTagMutation.isPending) return

    deleteTagMutation.mutate(
      {
        params: {
          tag_id: tagId,
        },
      },
      {
        onSuccess: () => {
          onTagsChange?.()
          options?.onSuccess?.()
        },
        onError: (error) => {
          toast.error(
            getErrorMessage(error) ??
              t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
          )
        },
      },
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['tag.manageTags'], { ns: 'common' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody ref={bodyRef} className="flex flex-wrap gap-2">
        <TagNameForm
          tags={tagList}
          label={t(($) => $['tag.addNew'])}
          inputClassName="w-25 max-w-full appearance-none rounded-lg border border-dashed border-divider-regular bg-transparent px-2 py-1 text-sm/5 text-text-secondary caret-primary-600 outline-hidden placeholder:text-text-quaternary focus:border-solid"
          pending={createTagMutation.isPending}
          onSave={(name) => createTagMutation.mutateAsync({ body: { name, type } })}
          onFinish={() => toast.success(t(($) => $['tag.created']))}
          onSaveError={(error) => toast.error(getErrorMessage(error) ?? t(($) => $['tag.failed']))}
        />
        {tagList.map((tag) => (
          <TagItemEditor
            key={tag.id}
            tag={tag}
            tags={tagList}
            onTagsChange={onTagsChange}
            onDelete={(targetTag, element) => {
              if (Number(targetTag.binding_count ?? 0) > 0) {
                deleteTagHandle.openWithPayload({
                  tag: targetTag,
                  adjacentFocusTargets: getAdjacentFocusTargets(element, (sibling) =>
                    sibling.querySelector<HTMLElement>('button, input'),
                  ),
                  fallbackFocus: { current: null },
                })
                return
              }
              deleteTag(targetTag.id)
            }}
          />
        ))}
      </DialogBody>
      <AlertDialog
        handle={deleteTagHandle}
        onOpenChange={(open, details) => {
          if (!open && deleteTagMutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent
            finalFocus={() => {
              const fallback = payload?.fallbackFocus.current
              if (!fallback) return true
              const target =
                payload.adjacentFocusTargets.find((element) => element.isConnected) ?? fallback
              target.focus({ preventScroll: true })
              return false
            }}
          >
            {payload && (
              <>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {`${t(($) => $['tag.delete'], { ns: 'common' })} "${payload.tag.name}"`}
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    {t(($) => $['tag.deleteTip'], { ns: 'common' })}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancelButton disabled={deleteTagMutation.isPending}>
                    {t(($) => $['operation.cancel'], { ns: 'common' })}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    loading={deleteTagMutation.isPending}
                    onClick={() => {
                      deleteTag(payload.tag.id, {
                        onSuccess: () => {
                          payload.fallbackFocus.current =
                            bodyRef.current?.querySelector<HTMLElement>('input') ?? null
                          deleteTagHandle.close()
                        },
                      })
                    }}
                  >
                    {t(($) => $['operation.confirm'], { ns: 'common' })}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </>
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}
