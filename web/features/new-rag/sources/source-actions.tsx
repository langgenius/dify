'use client'

import type { Source } from './source-models'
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
import { useMutation } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useKnowledgeSpacePermission } from '../space/context'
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
import { acceptSourceSnapshotAtom, sourcesKnowledgeSpaceIdAtom } from './state'
import { useSourceMutationRunner } from './use-source-mutation-runner'

export function SourceActions({
  ensureModelSetupReady,
  onEdit,
  onRemove,
  source,
}: {
  ensureModelSetupReady: () => Promise<boolean>
  onEdit?: () => void
  onRemove?: () => void
  source: Source
}) {
  const { t } = useTranslation(['knowledgeSpace', 'dataset', 'knowledgeSources'])
  const { t: tCommon } = useTranslation(['common'])
  const knowledgeSpaceId = useAtomValue(sourcesKnowledgeSpaceIdAtom)
  const acceptSourceSnapshot = useSetAtom(acceptSourceSnapshotAtom)
  const canManageSources = useKnowledgeSpacePermission('knowledge_space_document_write')
  const { pendingAction, runAction } = useSourceMutationRunner()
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

  if (!canEdit && !canRemove && !canSync && !canToggle && !sourceUri) return null

  return (
    <>
      {canSync && displayStatus === 'error' && (
        <Button
          className="@min-[768px]/knowledge-content:hidden @min-[1280px]/knowledge-content:inline-flex"
          size="sm"
          variant="secondary"
          loading={pendingAction === 'sync'}
          disabled={pendingAction !== undefined && pendingAction !== 'sync'}
          onClick={() => void retrySource()}
        >
          {tCommon(($) => $['operation.retry'])}
        </Button>
      )}
      <Menu modal={false}>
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
          {canEdit && onEdit && (
            <MenuItem onClick={onEdit} className="mb-px h-7 gap-2 px-2 system-sm-medium">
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
          {canRemove && onRemove && (
            <>
              {(canEdit || canSync || canToggle || sourceUri) && (
                <MenuSeparator className="my-px" />
              )}
              <MenuItem
                onClick={onRemove}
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
    </>
  )
}
