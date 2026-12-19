'use client'

import type { SkillDetailResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import {
  AlertDialog,
  AlertDialogContent,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { downloadBlob } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'
import { fetchSkillArchiveBlob } from '../client'
import { DeleteSkillDialogContent } from '../delete-dialog'
import { getSkillErrorCode } from '../error'

export function SkillDetailSidebarActions({
  canDelete,
  canEdit,
  detail,
  onBeforeExport,
  onRename,
}: {
  canDelete: boolean
  canEdit: boolean
  detail: SkillDetailResponse
  onBeforeExport?: () => Promise<unknown> | void
  onRename: () => void
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const [deleteSkillHandle] = useState(() => createAlertDialogHandle())
  const deletePendingRef = useRef(false)
  const router = useRouter()
  const duplicateMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.duplicate.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const exportMutation = useMutation({
    meta: { errorToast: false },
    mutationFn: async () => {
      await onBeforeExport?.()
      return fetchSkillArchiveBlob(detail.id)
    },
    onSuccess: (blob) => {
      downloadBlob({ data: blob, fileName: `${detail.name}.zip` })
    },
    onError: (error) => {
      toast.error(getErrorMessage(error) ?? tCommon(($) => $['operation.downloadFailed']))
    },
  })

  const handleDuplicate = () => {
    if (duplicateMutation.isPending) return

    duplicateMutation.mutate(
      {
        params: {
          skill_id: detail.id,
        },
      },
      {
        onSuccess: (copiedSkill) => {
          router.push(`/skills/${copiedSkill.id}?rename=true`)
        },
        onError: (error) => {
          toast.error(
            getSkillErrorCode(error) === 'skill_limit_exceeded'
              ? t(($) => $['skillManagement.errors.workspaceLimit'])
              : (getErrorMessage(error) ?? t(($) => $['skillManagement.duplicateFailed'])),
          )
        },
      },
    )
  }

  return (
    <>
      <Menu modal={false}>
        <MenuTrigger
          aria-label={t(($) => $['skillManagement.moreActions'], {
            name: detail.display_name,
          })}
          className="mt-px flex size-6 shrink-0 items-center justify-center rounded-md text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
        >
          <span aria-hidden className="i-ri-more-fill size-4 text-text-tertiary" />
        </MenuTrigger>
        <MenuContent align="end" className="w-40">
          {canEdit && (
            <MenuItem className="gap-2" onClick={onRename}>
              <span aria-hidden className="i-ri-edit-line size-4 shrink-0 text-text-tertiary" />
              <span>{tCommon(($) => $['operation.rename'])}</span>
            </MenuItem>
          )}
          {canEdit && (
            <MenuItem className="gap-2" onClick={handleDuplicate}>
              <span
                aria-hidden
                className="i-ri-file-copy-2-line size-4 shrink-0 text-text-tertiary"
              />
              <span>{tCommon(($) => $['operation.duplicate'])}</span>
            </MenuItem>
          )}
          <MenuItem
            className="gap-2"
            onClick={() => {
              if (!exportMutation.isPending) exportMutation.mutate()
            }}
          >
            <span
              aria-hidden
              className="i-ri-file-download-line size-4 shrink-0 text-text-tertiary"
            />
            <span>{tCommon(($) => $['operation.export'])}</span>
          </MenuItem>
          {canDelete && (
            <>
              <MenuSeparator />
              <MenuItem
                variant="destructive"
                className="gap-2"
                onClick={() => deleteSkillHandle.open(null)}
              >
                <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
                <span>{tCommon(($) => $['operation.delete'])}</span>
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
      <AlertDialog
        handle={deleteSkillHandle}
        onOpenChange={(open, details) => {
          if (!open && deletePendingRef.current && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) deletePendingRef.current = false
        }}
      >
        <AlertDialogContent>
          <DeleteSkillDialogContent
            skill={detail}
            referencedConfirmLabel={tCommon(($) => $['operation.confirm'])}
            onPendingChange={(pending) => {
              deletePendingRef.current = pending
            }}
            onDeleted={() => {
              toast.success(t(($) => $['skillManagement.deleteSuccess']))
              deleteSkillHandle.close()
              router.push('/skills')
            }}
          />
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
