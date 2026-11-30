import type { DatasetCardItem } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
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
  const triggerRef = React.useRef<HTMLButtonElement>(null)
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
  const datasetACLCapabilities = React.useMemo(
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
  const canUpgrade =
    knowledgeUpgrade.enabled &&
    datasetACLCapabilities.canEdit &&
    dataset.knowledge_fs_upgrade?.can_upgrade === true
  const canShowOperations =
    datasetACLCapabilities.canEdit ||
    datasetACLCapabilities.canImportExportDSL ||
    datasetACLCapabilities.canAccessConfig ||
    datasetACLCapabilities.canDelete

  if (!canShowOperations) return null

  return (
    <div
      className={cn(
        'pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)]',
        open
          ? 'opacity-100'
          : 'group-focus-within:opacity-100 group-hover:opacity-100 has-data-popup-open:opacity-100 [@media(hover:none)]:opacity-100',
      )}
    >
      <div
        className={cn(
          'flex items-center overflow-hidden rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs',
          open
            ? 'pointer-events-auto'
            : 'pointer-events-none group-focus-within:pointer-events-auto group-hover:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto',
        )}
      >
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
            {canUpgrade && (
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
            {dataset.runtime_mode === 'rag_pipeline' &&
              datasetACLCapabilities.canImportExportDSL && (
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
      </div>
    </div>
  )
}

export default React.memo(OperationsMenu)
