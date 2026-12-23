import type { DatasetCardItem } from '../types'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { KnowledgeCardActions } from '@/app/components/base/knowledge-card'
import {
  getStepByStepTourMenuContentProps,
  useStepByStepTourControlledMenu,
} from '@/app/components/step-by-step-tour/menu'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { useKnowledgeUpgrade } from '@/features/new-rag/upgrade/knowledge-upgrade-context-value'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getDatasetACLCapabilities } from '@/utils/permission'

type OperationsMenuProps = {
  dataset: DatasetCardItem
  openRenameModal: () => void
  handleExportPipeline: (include?: boolean) => void
  onDelete: () => void
  openAccessConfig: () => void
  stepByStepTourHighlightPart?: string
  stepByStepTourOpen?: boolean
}

const OperationsMenu = ({
  dataset,
  openRenameModal,
  handleExportPipeline,
  onDelete,
  openAccessConfig,
  stepByStepTourHighlightPart,
  stepByStepTourOpen,
}: OperationsMenuProps) => {
  const operationsMenu = useStepByStepTourControlledMenu({
    allowTriggerCloseWhileControlled: false,
    controlledOpen: stepByStepTourOpen,
  })
  const open = operationsMenu.open
  const setOpen = operationsMenu.onOpenChange
  const triggerRef = useRef<HTMLButtonElement>(null)
  const { t } = useTranslation(['common', 'datasetPipeline', 'navigation', 'knowledgeUpgrade'])
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const knowledgeUpgrade = useKnowledgeUpgrade()
  const { data: isRbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ rbac_enabled }) => rbac_enabled,
  })
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(dataset.permission_keys, {
        currentUserId,
        resourceMaintainer: dataset.maintainer ?? undefined,
        workspacePermissionKeys,
        isRbacEnabled,
      }),
    [
      dataset.maintainer,
      dataset.permission_keys,
      currentUserId,
      isRbacEnabled,
      workspacePermissionKeys,
    ],
  )
  const canShowUpgrade =
    knowledgeUpgrade.enabled &&
    datasetACLCapabilities.canEdit &&
    (dataset.knowledge_fs_upgrade?.can_upgrade === true ||
      dataset.knowledge_fs_upgrade?.block_reason === 'unsupported_document_source')
  const canShowOperations =
    datasetACLCapabilities.canEdit ||
    datasetACLCapabilities.canImportExportDSL ||
    datasetACLCapabilities.canAccessConfig ||
    datasetACLCapabilities.canDelete

  if (!canShowOperations) return null

  return (
    <KnowledgeCardActions open={open}>
      <Menu modal={false} open={open} onOpenChange={setOpen}>
        <MenuTrigger
          ref={triggerRef}
          render={
            <IconButton
              size="lg"
              aria-label={t(($) => $['operation.moreActionsFor'], {
                ns: 'common',
                name: dataset.name,
              })}
              className="data-popup-open:bg-state-base-hover"
            >
              <span aria-hidden className="i-ri-more-fill size-4.5 text-text-tertiary" />
            </IconButton>
          }
        />
        <MenuContent
          align="end"
          {...getStepByStepTourMenuContentProps({ highlightPart: stepByStepTourHighlightPart })}
          className="min-w-44"
        >
          {canShowUpgrade && (
            <>
              <MenuItem
                className="gap-2 text-text-accent"
                onClick={() => knowledgeUpgrade.requestUpgrade(dataset, triggerRef)}
              >
                <span aria-hidden className="i-ri-arrow-up-circle-line size-4" />
                {t(($) => $['upgrade.menuLabel'], { ns: 'knowledgeUpgrade' })}
              </MenuItem>
              <MenuSeparator />
            </>
          )}
          {datasetACLCapabilities.canEdit && (
            <MenuItem className="gap-2" onClick={openRenameModal}>
              <span aria-hidden className="i-ri-edit-line size-4 text-text-tertiary" />
              {t(($) => $['operation.edit'], { ns: 'common' })}
            </MenuItem>
          )}
          {dataset.runtime_mode === 'rag_pipeline' && datasetACLCapabilities.canImportExportDSL && (
            <MenuItem className="gap-2" onClick={() => handleExportPipeline()}>
              <span aria-hidden className="i-ri-file-download-line size-4 text-text-tertiary" />
              {t(($) => $['operations.exportPipeline'], { ns: 'datasetPipeline' })}
            </MenuItem>
          )}
          {datasetACLCapabilities.canAccessConfig && (
            <MenuItem className="gap-2" onClick={openAccessConfig}>
              <span aria-hidden className="i-ri-lock-line size-4 text-text-tertiary" />
              {t(($) => $['settings.resourceAccess'], { ns: 'navigation' })}
            </MenuItem>
          )}
          {datasetACLCapabilities.canDelete && (
            <>
              <MenuSeparator />
              <MenuItem className="gap-2" variant="destructive" onClick={onDelete}>
                <span aria-hidden className="i-ri-delete-bin-line size-4" />
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
    </KnowledgeCardActions>
  )
}

export default memo(OperationsMenu)
