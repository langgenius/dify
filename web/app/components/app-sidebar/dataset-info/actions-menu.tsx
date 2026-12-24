import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { AlertDialog, AlertDialogContent } from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useMutation, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { DeleteDatasetConfirmation } from '@/app/components/datasets/delete-dataset-confirmation'
import RenameDatasetModal from '@/app/components/datasets/rename-modal'
import { toast } from '@/app/notifications'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { downloadBlob } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'
import { getDatasetACLCapabilities } from '@/utils/permission'

type DropDownProps = {
  expand: boolean
  triggerClassName?: string
}

const DropDown = ({ expand, triggerClassName }: DropDownProps) => {
  const { t } = useTranslation(['app', 'common', 'dataset', 'datasetPipeline', 'navigation'])
  const navigate = useNavigate()
  const [renameOpen, setRenameOpen] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const deletion = useMutation(
    consoleQuery.datasets.byDatasetId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const dataset = useDatasetDetailContextWithSelector(
    (state) => state.dataset,
  ) as DatasetDetailWithPartialMembersResponse
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isRbacEnabled = systemFeatures.rbac_enabled
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(dataset?.permission_keys, {
        currentUserId,
        resourceMaintainer: dataset?.maintainer,
        workspacePermissionKeys,
        isRbacEnabled,
      }),
    [
      dataset?.maintainer,
      dataset?.permission_keys,
      currentUserId,
      isRbacEnabled,
      workspacePermissionKeys,
    ],
  )
  const canShowOperations =
    datasetACLCapabilities.canEdit ||
    datasetACLCapabilities.canImportExportDSL ||
    datasetACLCapabilities.canAccessConfig ||
    datasetACLCapabilities.canDelete

  const queryClient = useQueryClient()
  const refreshDataset = useCallback(() => {
    void invalidateQueryKeys(queryClient, [
      consoleQuery.datasets.get.key(),
      consoleQuery.datasets.byDatasetId.get.queryKey({
        input: { params: { dataset_id: dataset.id } },
      }),
    ])
  }, [dataset.id, queryClient])

  const { mutateAsync: exportPipelineConfig } = useMutation(
    consoleQuery.rag.pipelines.byPipelineId.exports.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const handleExportPipeline = useCallback(
    async (include = false) => {
      const { pipeline_id, name } = dataset
      if (!pipeline_id) return
      try {
        const { data } = await exportPipelineConfig({
          params: { pipeline_id },
          query: { include_secret: String(include) },
        })
        const file = new Blob([data], { type: 'application/yaml' })
        downloadBlob({ data: file, fileName: `${name}.pipeline` })
      } catch (error) {
        toast.error(getErrorMessage(error) ?? t(($) => $.exportFailed, { ns: 'app' }))
      }
    },
    [dataset, exportPipelineConfig, t],
  )

  const openAccessConfig = useCallback(() => {
    void navigate(`/datasets/${dataset.id}/access-config`)
  }, [dataset.id, navigate])

  if (!canShowOperations) return null

  return (
    <Menu>
      <MenuTrigger
        render={
          <IconButton
            aria-label={t(($) => $['operation.more'], { ns: 'common' })}
            size={expand ? 'lg' : 'md'}
            className={cn('data-popup-open:bg-state-base-hover', triggerClassName)}
          >
            <span aria-hidden className="i-ri-more-fill size-4" />
          </IconButton>
        }
      />
      <MenuContent
        side={expand ? 'bottom' : 'right'}
        align={expand ? 'end' : 'start'}
        className="w-50"
      >
        {datasetACLCapabilities.canEdit && (
          <MenuItem onClick={() => setRenameOpen(true)}>
            <span aria-hidden className="i-ri-edit-line size-4 text-text-tertiary" />
            {t(($) => $['operation.edit'], { ns: 'common' })}
          </MenuItem>
        )}
        {datasetACLCapabilities.canImportExportDSL && dataset.runtime_mode === 'rag_pipeline' && (
          <MenuItem onClick={() => void handleExportPipeline()}>
            <span aria-hidden className="i-ri-file-download-line size-4 text-text-tertiary" />
            {t(($) => $['operations.exportPipeline'], { ns: 'datasetPipeline' })}
          </MenuItem>
        )}
        {datasetACLCapabilities.canAccessConfig && (
          <MenuItem onClick={openAccessConfig}>
            <span aria-hidden className="i-ri-lock-2-line size-4 text-text-tertiary" />
            {t(($) => $['settings.resourceAccess'], { ns: 'navigation' })}
          </MenuItem>
        )}
        {datasetACLCapabilities.canDelete && (
          <>
            <MenuSeparator />
            <MenuItem variant="destructive" onClick={() => setDeleteOpen(true)}>
              <span aria-hidden className="i-ri-delete-bin-line size-4 text-text-tertiary" />
              {t(($) => $['operation.delete'], { ns: 'common' })}
            </MenuItem>
          </>
        )}
      </MenuContent>
      <RenameDatasetModal
        open={renameOpen}
        dataset={dataset}
        onOpenChange={setRenameOpen}
        onSuccess={refreshDataset}
      />
      <AlertDialog
        open={deleteOpen}
        onOpenChange={(open, details) => {
          if (!open && deletion.isPending) {
            details.cancel()
            return
          }
          setDeleteOpen(open)
        }}
        onOpenChangeComplete={(open) => {
          if (!open) deletion.reset()
        }}
      >
        <AlertDialogContent>
          <DeleteDatasetConfirmation
            datasetId={dataset.id}
            isPending={deletion.isPending}
            error={deletion.error}
            onConfirm={() => {
              if (deletion.isPending) return
              deletion.mutate(
                { params: { dataset_id: dataset.id } },
                {
                  onSuccess: () => {
                    setDeleteOpen(false)
                    void navigate('/datasets', { replace: true })
                  },
                },
              )
            }}
          />
        </AlertDialogContent>
      </AlertDialog>
    </Menu>
  )
}

export default memo(DropDown)
