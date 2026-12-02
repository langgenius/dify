import type { OperationName } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Separator } from '@langgenius/dify-ui/separator'
import { Switch } from '@langgenius/dify-ui/switch'
import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import * as React from 'react'
import { useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { isDownloadableFileDocument } from '@/app/components/datasets/documents/document-source'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { DataSourceType, DocumentActionType } from '@/models/datasets'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { resolveNextDocumentStatus } from '@/service/console/document-status'
import { asyncRunSafe } from '@/utils'
import { downloadUrl } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'

type OperationsProps = {
  onRename: () => void
  embeddingAvailable: boolean
  detail: {
    id: string
    name?: string | null
    enabled?: boolean | null
    archived?: boolean | null
    data_source_type?: string | null
    data_source_info?: Record<string, unknown> | null
    doc_form?: string | null
    display_status?: string | null
  }
  datasetId: string
  onDelete: () => void
  onUpdate: (operationName?: string) => void
  scene?: 'list' | 'detail'
  className?: string
  canEdit: boolean
  canDownload: boolean
  canDelete: boolean
  canViewSettings: boolean
}
const Operations = ({
  onRename,
  embeddingAvailable,
  datasetId,
  detail,
  onUpdate,
  onDelete,
  scene = 'list',
  className = '',
  canEdit,
  canDownload,
  canDelete,
  canViewSettings,
}: OperationsProps) => {
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isNonCloudEdition = deploymentEdition === 'COMMUNITY' || deploymentEdition === 'ENTERPRISE'
  const { id, name, data_source_type, data_source_info, display_status } = detail
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const router = useRouter()
  const documents = consoleQuery.datasets.byDatasetId.documents
  const {
    mutateAsync: changeDocumentStatus,
    isPending: isChangingStatus,
    variables: statusVariables,
  } = useMutation(
    documents.status.byAction.batch.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const pendingStatusChangeRef = useRef(false)
  const pendingStatusAction = isChangingStatus ? statusVariables?.params.action : undefined
  const optimisticStatus = pendingStatusAction
    ? resolveNextDocumentStatus(
        { enabled: detail.enabled, archived: detail.archived, display_status },
        pendingStatusAction,
      )
    : undefined
  const enabled = optimisticStatus?.enabled ?? detail.enabled ?? false
  const archived = optimisticStatus?.archived ?? detail.archived ?? false
  const { mutateAsync: downloadDocument, isPending: isDownloading } = useMutation(
    documents.byDocumentId.download.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: syncNotionDocument } = useMutation(
    documents.byDocumentId.notion.sync.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: syncWebsiteDocument } = useMutation(
    documents.byDocumentId.websiteSync.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: generateSummary } = useMutation(
    documents.generateSummary.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: pauseDocument } = useMutation(
    documents.byDocumentId.processing.pause.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: resumeDocument } = useMutation(
    documents.byDocumentId.processing.resume.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const isListScene = scene === 'list'
  const canShowRenameAction = canEdit && !archived
  const canShowSummaryAction = canEdit && !archived && isNonCloudEdition
  const canShowSettingsAction = canViewSettings
  const canShowDownloadAction =
    canDownload && isDownloadableFileDocument(data_source_type, data_source_info)
  const canShowSyncAction =
    canEdit &&
    !archived &&
    (data_source_type === DataSourceType.NOTION || data_source_type === DataSourceType.WEB)
  const canShowPauseAction = canEdit && !archived && display_status?.toLowerCase() === 'indexing'
  const canShowResumeAction = canEdit && !archived && display_status?.toLowerCase() === 'paused'
  const canShowArchiveAction = canEdit && !archived
  const canShowUnarchiveAction = canEdit && archived
  const canShowDeleteAction = canDelete
  const canShowPrimarySection =
    canShowRenameAction ||
    canShowSummaryAction ||
    canShowSettingsAction ||
    canShowDownloadAction ||
    canShowSyncAction
  const canShowStatusSection =
    canShowPauseAction || canShowResumeAction || canShowArchiveAction || canShowUnarchiveAction
  const hasOperationsMenu =
    embeddingAvailable && (canShowPrimarySection || canShowStatusSection || canShowDeleteAction)
  const onOperate = useCallback(
    async (operationName: Exclude<OperationName, 'delete'>) => {
      if (!canEdit) return
      const isStatusMutation =
        operationName === 'archive' ||
        operationName === 'un_archive' ||
        operationName === 'enable' ||
        operationName === 'disable'
      if (isStatusMutation && (pendingStatusChangeRef.current || isChangingStatus)) return
      if (isStatusMutation) pendingStatusChangeRef.current = true

      const documentParams = { dataset_id: datasetId, document_id: id }
      const runOperation = (): Promise<unknown> => {
        switch (operationName) {
          case 'archive':
          case 'un_archive':
          case 'enable':
          case 'disable':
            return changeDocumentStatus({
              params: { dataset_id: datasetId, action: operationName },
              query: { document_id: [id] },
            })
          case 'sync':
            return data_source_type === 'notion_import'
              ? syncNotionDocument({ params: documentParams })
              : syncWebsiteDocument({ params: documentParams })
          case 'summary':
            return generateSummary({
              params: { dataset_id: datasetId },
              body: { document_list: [id] },
            })
          case 'pause':
            return pauseDocument({ params: documentParams })
          case 'resume':
            return resumeDocument({ params: documentParams })
        }
      }
      try {
        const [e] = await asyncRunSafe(runOperation())
        if (!e) {
          // The switch already shows the result of enable and disable.
          if (operationName !== 'enable' && operationName !== 'disable')
            toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
          onUpdate(operationName)
        } else {
          toast.error(
            getErrorMessage(e) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
          )
        }
      } finally {
        if (isStatusMutation) pendingStatusChangeRef.current = false
      }
    },
    [
      canEdit,
      changeDocumentStatus,
      data_source_type,
      datasetId,
      generateSummary,
      id,
      isChangingStatus,
      onUpdate,
      pauseDocument,
      resumeDocument,
      syncNotionDocument,
      syncWebsiteDocument,
      t,
    ],
  )
  const handleSwitch = useCallback(
    (operationName: 'enable' | 'disable') => {
      if (!canEdit || pendingStatusChangeRef.current || isChangingStatus || archived) return
      if (operationName === DocumentActionType.enable && enabled) return
      if (operationName === DocumentActionType.disable && !enabled) return
      void onOperate(operationName)
    },
    [archived, canEdit, enabled, isChangingStatus, onOperate],
  )
  const stopPropagation = useCallback((e: React.SyntheticEvent) => {
    e.stopPropagation()
  }, [])
  const handleDownload = useCallback(async () => {
    if (!canDownload) return
    // Avoid repeated clicks while the signed URL request is in-flight.
    if (isDownloading) return
    // Request a signed URL first (it points to `/files/<id>/file-preview?...&as_attachment=true`).
    const [e, res] = await asyncRunSafe(
      downloadDocument({ params: { dataset_id: datasetId, document_id: id } }),
    )
    if (e || !res?.url) {
      toast.error(
        getErrorMessage(e) ?? t(($) => $['actionMsg.downloadUnsuccessfully'], { ns: 'common' }),
      )
      return
    }
    // Trigger download without navigating away (helps avoid duplicate downloads in some browsers).
    downloadUrl({ url: res.url, fileName: name ?? undefined })
  }, [canDownload, datasetId, downloadDocument, id, isDownloading, name, t])
  const handleMenuOperation = useCallback(
    (operationName: Exclude<OperationName, 'delete'>) => {
      void onOperate(operationName)
    },
    [onOperate],
  )
  const handleDeleteClick = useCallback(() => {
    if (!canDelete) return

    onDelete()
  }, [canDelete, onDelete])
  const handleDownloadClick = useCallback(
    (evt: React.MouseEvent<HTMLElement>) => {
      evt.preventDefault()
      evt.stopPropagation()
      evt.nativeEvent.stopImmediatePropagation?.()
      if (!canDownload) return

      void handleDownload()
    },
    [canDownload, handleDownload],
  )
  const menuActionClassName = 'h-9 w-[calc(100%-8px)] gap-2 px-3 py-2 text-start'
  const menuDeleteActionClassName = cn(menuActionClassName, 'group')
  const handleSettingsClick = useCallback(
    (evt: React.MouseEvent<HTMLElement>) => {
      evt.preventDefault()
      evt.stopPropagation()
      evt.nativeEvent.stopImmediatePropagation?.()
      if (!canViewSettings) return

      router.push(`/datasets/${datasetId}/documents/${detail.id}/settings`)
    },
    [canViewSettings, datasetId, detail.id, router],
  )
  const settingsMenuItem = (
    <MenuItem className={menuActionClassName} onClick={handleSettingsClick}>
      <span aria-hidden className="i-ri-equalizer-2-line size-4 text-text-tertiary" />
      <span className="text-sm text-text-secondary">
        {t(($) => $['list.action.settings'], { ns: 'datasetDocuments' })}
      </span>
    </MenuItem>
  )
  const enabledLabel = `${t(($) => $['list.status.enabled'], { ns: 'datasetDocuments' })}: ${name}`
  const renderListSwitch = () => {
    if (!canEdit)
      return (
        <Switch
          aria-label={enabledLabel}
          checked={archived ? false : enabled}
          onCheckedChange={noop}
          disabled={true}
          size="md"
        />
      )

    if (archived) {
      return (
        <Popover>
          <PopoverTrigger
            nativeButton={false}
            openOnHover
            render={
              <div>
                <Switch
                  aria-label={enabledLabel}
                  checked={false}
                  onCheckedChange={noop}
                  disabled={true}
                  size="md"
                />
              </div>
            }
          />
          <PopoverContent className="px-3 py-2 system-xs-regular font-semibold text-text-tertiary">
            {t(($) => $['list.action.enableWarning'], { ns: 'datasetDocuments' })}
          </PopoverContent>
        </Popover>
      )
    }

    return (
      <Switch
        aria-label={enabledLabel}
        checked={enabled}
        onCheckedChange={(v) => handleSwitch(v ? 'enable' : 'disable')}
        size="md"
      />
    )
  }

  return (
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- Only stops child control events from reaching row navigation.
    <div className="flex items-center" onClick={stopPropagation} onKeyDown={stopPropagation}>
      {isListScene && !embeddingAvailable && (
        <Switch
          aria-label={enabledLabel}
          checked={false}
          onCheckedChange={noop}
          disabled={true}
          size="md"
        />
      )}
      {isListScene && embeddingAvailable && (
        <>
          {renderListSwitch()}
          {hasOperationsMenu && (
            <Separator decorative className="ms-4 me-2 h-3" orientation="vertical" />
          )}
        </>
      )}
      {hasOperationsMenu && (
        <>
          <Menu>
            <MenuTrigger
              aria-label={t(($) => $['operation.more'], { ns: 'common' })}
              className={cn(
                isListScene
                  ? 'size-6! rounded-md border-none! p-1! hover:bg-state-base-hover!'
                  : 'border-[0.5px]! border-components-button-secondary-border! bg-components-button-secondary-bg! p-2! shadow-xs shadow-shadow-shadow-3 hover:border-components-button-secondary-border-hover! hover:bg-components-button-secondary-bg-hover!',
                'inline-flex items-center justify-center',
                !isListScene && 'size-8! rounded-lg backdrop-blur-[5px]',
                isListScene && 'bg-transparent!',
                'data-popup-open:shadow-none! data-popup-open:hover:bg-state-base-hover!',
              )}
              onClick={(e) => {
                e.stopPropagation()
                e.preventDefault()
              }}
            >
              <div className="inline-block size-4 bg-contain bg-center bg-no-repeat align-middle">
                <span
                  aria-hidden
                  className="i-ri-more-fill size-4 text-components-button-secondary-text"
                />
              </div>
            </MenuTrigger>
            <MenuContent align="end" className={cn('w-50', className)}>
              {canShowPrimarySection && (
                <>
                  {canShowRenameAction && (
                    <MenuItem className={menuActionClassName} onClick={onRename}>
                      <span aria-hidden className="i-ri-edit-line size-4 text-text-tertiary" />
                      <span className="text-sm text-text-secondary">
                        {t(($) => $['list.table.rename'], { ns: 'datasetDocuments' })}
                      </span>
                    </MenuItem>
                  )}
                  {canShowSummaryAction && (
                    <MenuItem
                      className={menuActionClassName}
                      onClick={() => handleMenuOperation('summary')}
                    >
                      <span
                        aria-hidden
                        className="i-custom-vender-knowledge-search-lines-sparkle size-4 text-text-tertiary"
                      />
                      <span className="text-sm text-text-secondary">
                        {t(($) => $['list.action.summary'], { ns: 'datasetDocuments' })}
                      </span>
                    </MenuItem>
                  )}
                  {canShowSettingsAction && settingsMenuItem}
                  {canShowDownloadAction && (
                    <MenuItem className={menuActionClassName} onClick={handleDownloadClick}>
                      <span
                        aria-hidden
                        className="i-ri-download-2-line size-4 text-text-tertiary"
                      />
                      <span className="text-sm text-text-secondary">
                        {t(($) => $['list.action.download'], { ns: 'datasetDocuments' })}
                      </span>
                    </MenuItem>
                  )}
                  {canShowSyncAction && (
                    <MenuItem
                      className={menuActionClassName}
                      onClick={() => handleMenuOperation('sync')}
                    >
                      <span aria-hidden className="i-ri-loop-left-line size-4 text-text-tertiary" />
                      <span className="text-sm text-text-secondary">
                        {t(($) => $['list.action.sync'], { ns: 'datasetDocuments' })}
                      </span>
                    </MenuItem>
                  )}
                  {(canShowStatusSection || canShowDeleteAction) && (
                    <MenuSeparator className="h-[0.5px] w-full shrink-0 bg-divider-regular" />
                  )}
                </>
              )}
              {canShowPauseAction && (
                <MenuItem
                  className={menuActionClassName}
                  onClick={() => handleMenuOperation('pause')}
                >
                  <span aria-hidden className="i-ri-pause-circle-line size-4 text-text-tertiary" />
                  <span className="text-sm text-text-secondary">
                    {t(($) => $['list.action.pause'], { ns: 'datasetDocuments' })}
                  </span>
                </MenuItem>
              )}
              {canShowResumeAction && (
                <MenuItem
                  className={menuActionClassName}
                  onClick={() => handleMenuOperation('resume')}
                >
                  <span aria-hidden className="i-ri-play-circle-line size-4 text-text-tertiary" />
                  <span className="text-sm text-text-secondary">
                    {t(($) => $['list.action.resume'], { ns: 'datasetDocuments' })}
                  </span>
                </MenuItem>
              )}
              {canShowArchiveAction && (
                <MenuItem
                  className={menuActionClassName}
                  onClick={() => handleMenuOperation('archive')}
                >
                  <span aria-hidden className="i-ri-archive-2-line size-4 text-text-tertiary" />
                  <span className="text-sm text-text-secondary">
                    {t(($) => $['list.action.archive'], { ns: 'datasetDocuments' })}
                  </span>
                </MenuItem>
              )}
              {canShowUnarchiveAction && (
                <MenuItem
                  className={menuActionClassName}
                  onClick={() => handleMenuOperation('un_archive')}
                >
                  <span aria-hidden className="i-ri-archive-2-line size-4 text-text-tertiary" />
                  <span className="text-sm text-text-secondary">
                    {t(($) => $['list.action.unarchive'], { ns: 'datasetDocuments' })}
                  </span>
                </MenuItem>
              )}
              {canShowDeleteAction && (
                <MenuItem
                  variant="destructive"
                  className={menuDeleteActionClassName}
                  onClick={handleDeleteClick}
                >
                  <span
                    aria-hidden
                    className="i-ri-delete-bin-line size-4 text-text-tertiary group-data-highlighted:text-text-destructive"
                  />
                  <span className="text-sm text-text-secondary group-data-highlighted:text-text-destructive">
                    {t(($) => $['list.action.delete'], { ns: 'datasetDocuments' })}
                  </span>
                </MenuItem>
              )}
            </MenuContent>
          </Menu>
        </>
      )}
    </div>
  )
}
export default React.memo(Operations)
