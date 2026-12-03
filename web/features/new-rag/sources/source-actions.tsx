'use client'

import type { SourceAction, SourceEditValues } from './source-list-model'
import type { Source } from './source-models'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLinkItem,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getErrorMessage } from '@/utils/error-message'
import { knowledgeFsRequestFailureMessageKey } from '../knowledge-fs-task-error'
import { useKnowledgeSpacePermission } from '../space/context'
import { SourceEditDialog } from './source-edit-dialog'
import { createIdempotencyKey, getOpenableSourceUri } from './source-list-model'
import {
  initialSourceWorkflowId,
  sourceAsyncImportWorkflowId,
  sourceDisplayStatus,
  sourceFromApi,
  sourceStatusWithSyncWorkflow,
  sourceWorkflowFromApi,
  sourceWorkflowIsActive,
} from './source-models'
import {
  acceptSourceSnapshotAtom,
  removeSourceFromListAtom,
  sourcesKnowledgeSpaceIdAtom,
} from './state'

export function SourceActions({
  ensureModelSetupReady,
  source,
}: {
  ensureModelSetupReady: () => Promise<boolean>
  source: Source
}) {
  const { t } = useTranslation(['knowledgeSpace', 'dataset', 'knowledgeSources'])
  const { t: tCommon } = useTranslation(['common'])
  const { t: tError } = useTranslation(['knowledgeErrors'])
  const queryClient = useQueryClient()
  const knowledgeSpaceId = useAtomValue(sourcesKnowledgeSpaceIdAtom)
  const acceptSourceSnapshot = useSetAtom(acceptSourceSnapshotAtom)
  const removeSourceFromList = useSetAtom(removeSourceFromListAtom)
  const canManageSources = useKnowledgeSpacePermission('knowledge_space_document_write')
  const [pendingAction, setPendingAction] = useState<SourceAction>()
  const [menuOpen, setMenuOpen] = useState(false)
  const [editDialogOpen, setEditDialogOpen] = useState(false)
  const [removeDialogOpen, setRemoveDialogOpen] = useState(false)
  const syncWorkflow = source.syncWorkflow
  const displayStatus = sourceDisplayStatus(source)
  const initializing = displayStatus === 'initializing'
  const initialWorkflowId = initialSourceWorkflowId(source)
  const initialImportRetrying = Boolean(initialWorkflowId) && displayStatus === 'syncing'
  const canEdit = canManageSources && !initializing && !initialWorkflowId
  const canRemove = canManageSources && !initializing && !initialImportRetrying
  const canSync = canManageSources && !initializing && displayStatus !== 'syncing'
  const canToggle = canManageSources && !initializing && !initialWorkflowId
  const syncAction = displayStatus === 'error' ? 'retry' : 'sync'
  const sourceUri = getOpenableSourceUri(source.uri)
  const spaceApi = consoleQuery.knowledgeFs.spaces.byControlSpaceId
  const noErrorToast = { meta: { errorToast: false as const } }
  const { mutateAsync: requestSync } = useMutation(
    spaceApi.sources.bySourceId.sync.post.mutationOptions(noErrorToast),
  )
  const { mutateAsync: requestWorkflowRetry } = useMutation(
    spaceApi.sourceWorkflows.byRunId.retry.post.mutationOptions(noErrorToast),
  )
  const { mutateAsync: requestSourcePatch } = useMutation(
    spaceApi.sources.bySourceId.patch.mutationOptions(noErrorToast),
  )
  const { mutateAsync: requestSourceDelete } = useMutation(
    spaceApi.sources.bySourceId.delete.mutationOptions(noErrorToast),
  )

  const runAction = async <Result,>(
    action: SourceAction,
    mutation: () => Promise<Result>,
    onAccepted?: (result: Result) => void,
    beforeAction?: () => Promise<boolean>,
  ) => {
    if (pendingAction) return false
    setPendingAction(action)
    try {
      if (beforeAction && !(await beforeAction())) return false
      let result: Result
      try {
        result = await mutation()
      } catch (error) {
        const messageKey = await knowledgeFsRequestFailureMessageKey(error)
        toast.error(
          messageKey
            ? tError(($) => $[messageKey])
            : (getErrorMessage(error) ?? t(($) => $.sourcesErrorDescription)),
        )
        try {
          await invalidateQueryKeys(queryClient, [
            consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.get.key(),
          ])
        } catch {
          return false
        }
        return false
      }
      onAccepted?.(result)

      try {
        await queryClient.invalidateQueries(
          {
            queryKey: consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.get.key(),
          },
          { throwOnError: true },
        )
      } catch {
        // The accepted mutation is already reflected by the feature graph.
      }
      return true
    } finally {
      setPendingAction(undefined)
    }
  }

  const applyAcceptedWorkflow = (workflow: Parameters<typeof sourceWorkflowFromApi>[0]) => {
    const run = sourceWorkflowFromApi(workflow)
    acceptSourceSnapshot({
      ...source,
      syncWorkflow: run,
      status: sourceStatusWithSyncWorkflow(source.status, run),
    })
  }

  const syncSource = () =>
    runAction(
      'sync',
      () =>
        requestSync({
          headers: { 'Idempotency-Key': createIdempotencyKey() },
          params: { control_space_id: knowledgeSpaceId, source_id: source.id },
        }),
      applyAcceptedWorkflow,
      ensureModelSetupReady,
    )

  const retrySource = () => {
    const retryWorkflowId =
      initialWorkflowId ?? sourceAsyncImportWorkflowId(source) ?? syncWorkflow?.id
    if (!retryWorkflowId) return syncSource()

    return runAction(
      'sync',
      () =>
        requestWorkflowRetry({
          params: { control_space_id: knowledgeSpaceId, run_id: retryWorkflowId },
        }),
      applyAcceptedWorkflow,
      ensureModelSetupReady,
    )
  }

  const toggleSource = () =>
    runAction(
      'toggle',
      async () =>
        sourceFromApi(
          await requestSourcePatch({
            body: {
              ...(source.version === undefined ? {} : { expectedVersion: source.version }),
              status: source.status === 'disabled' ? 'active' : 'disabled',
            },
            params: { control_space_id: knowledgeSpaceId, source_id: source.id },
          }),
        ),
      (updatedSource) => {
        const nextSyncWorkflow =
          updatedSource.syncWorkflow ??
          (sourceWorkflowIsActive(source.syncWorkflow) ? source.syncWorkflow : undefined)
        acceptSourceSnapshot({
          ...updatedSource,
          lastSyncedAt: updatedSource.lastSyncedAt ?? source.lastSyncedAt,
          status: sourceStatusWithSyncWorkflow(updatedSource.status, nextSyncWorkflow),
          syncWorkflow: nextSyncWorkflow,
          syncPolicy: updatedSource.syncPolicy ?? source.syncPolicy,
        })
      },
    )

  const editSource = (values: SourceEditValues) =>
    runAction(
      'edit',
      async () =>
        sourceFromApi(
          await requestSourcePatch({
            body: values,
            params: { control_space_id: knowledgeSpaceId, source_id: source.id },
          }),
          { useResponseStatus: true },
        ),
      acceptSourceSnapshot,
    )

  const removeSource = () =>
    runAction(
      'remove',
      async () => {
        if (source.version === undefined) throw new Error('Source version is required')
        return requestSourceDelete({
          body: { expectedRevision: source.version },
          headers: { 'Idempotency-Key': createIdempotencyKey() },
          params: { control_space_id: knowledgeSpaceId, source_id: source.id },
          query: { documents: 'keep' },
        })
      },
      () => removeSourceFromList(source.id),
    )

  const openEditDialog = () => {
    setMenuOpen(false)
    setEditDialogOpen(true)
  }

  if (!canEdit && !canRemove && !canSync && !canToggle && !sourceUri) return null

  return (
    <>
      {canSync && displayStatus === 'error' && (
        <Button
          className="@min-[768px]/knowledge-content:hidden @min-[1280px]/knowledge-content:inline-flex"
          size="small"
          variant="secondary"
          loading={pendingAction === 'sync'}
          disabled={pendingAction !== undefined && pendingAction !== 'sync'}
          onClick={() => void retrySource()}
        >
          {tCommon(($) => $['operation.retry'])}
        </Button>
      )}
      <Menu modal={false} open={menuOpen} onOpenChange={setMenuOpen}>
        <MenuTrigger
          aria-label={t(($) => $.sourceActions, { ns: 'knowledgeSources', name: source.name })}
          disabled={Boolean(pendingAction)}
          className="flex size-7 items-center justify-center rounded-md text-text-tertiary hover:bg-state-base-hover disabled:cursor-not-allowed disabled:text-text-disabled"
        >
          <span
            aria-hidden
            className={cn(
              'size-4.5',
              pendingAction ? 'i-ri-loader-4-line animate-spin' : 'i-ri-more-fill',
            )}
          />
        </MenuTrigger>
        <MenuContent align="end" className="w-50">
          {canSync && (
            <MenuItem
              onClick={() => void (syncAction === 'retry' ? retrySource() : syncSource())}
              className="mb-px h-7 gap-2 px-2 system-sm-medium"
            >
              <span aria-hidden className="i-ri-refresh-line size-4" />
              {syncAction === 'retry'
                ? tCommon(($) => $['operation.retry'])
                : t(($) => $.syncNow, { ns: 'knowledgeSources' })}
            </MenuItem>
          )}
          {sourceUri && (
            <MenuLinkItem
              render={
                <a
                  aria-label={t(($) => $.openSource)}
                  href={sourceUri}
                  target="_blank"
                  rel="noopener noreferrer"
                />
              }
              className="mb-px h-7 gap-2 px-2 system-sm-medium"
            >
              <span aria-hidden className="i-ri-external-link-line size-4" />
              {t(($) => $.openSource)}
            </MenuLinkItem>
          )}
          {canEdit && (
            <MenuItem onClick={openEditDialog} className="mb-px h-7 gap-2 px-2 system-sm-medium">
              <span aria-hidden className="i-ri-edit-line size-4" />
              {tCommon(($) => $['operation.edit'])}
            </MenuItem>
          )}
          {canToggle && (
            <MenuItem
              onClick={() => void toggleSource()}
              className="h-7 gap-2 px-2 system-sm-medium"
            >
              <span
                aria-hidden
                className={cn(
                  'size-4',
                  source.status === 'disabled'
                    ? 'i-ri-checkbox-circle-line'
                    : 'i-ri-indeterminate-circle-line',
                )}
              />
              {source.status === 'disabled'
                ? t(($) => $.enable, { ns: 'dataset' })
                : t(($) => $.disableSource)}
            </MenuItem>
          )}
          {canRemove && (
            <>
              {(canEdit || canSync || canToggle || sourceUri) && (
                <MenuSeparator className="my-px" />
              )}
              <MenuItem
                onClick={() => {
                  setMenuOpen(false)
                  setRemoveDialogOpen(true)
                }}
                variant="destructive"
                className="h-7 gap-2 px-2 system-sm-medium"
              >
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
                {t(($) => $.removeSource, { ns: 'knowledgeSources' })}
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
      <SourceEditDialog
        controlSpaceId={knowledgeSpaceId}
        onEdit={editSource}
        onOpenChange={setEditDialogOpen}
        open={editDialogOpen}
        pending={pendingAction === 'edit'}
        source={source}
      />
      <AlertDialog open={removeDialogOpen} onOpenChange={setRemoveDialogOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{tCommon(($) => $['operation.deleteConfirmTitle'])}</AlertDialogTitle>
            <AlertDialogDescription>
              {tCommon(($) => $['operation.confirmAction'])}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton variant="secondary">
              {tCommon(($) => $['operation.cancel'])}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              tone="destructive"
              loading={pendingAction === 'remove'}
              onClick={() =>
                void removeSource().then((removed) => {
                  if (removed) setRemoveDialogOpen(false)
                })
              }
            >
              {t(($) => $.removeSource, { ns: 'knowledgeSources' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
