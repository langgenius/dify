'use client'
import type { SegmentImportStatus } from '@/types/dataset'
import { cn } from '@langgenius/dify-ui/cn'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanUpgradeModal } from '@/app/components/billing/plan-upgrade-modal'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { segmentImportStatus } from '@/types/dataset'

type SegmentAddProps = {
  importStatus: SegmentImportStatus | undefined
  clearImportStatus: () => void
  showNewSegmentModal: () => void
  showBatchModal: () => void
  embedding: boolean
}

export function SegmentAdd({
  importStatus,
  clearImportStatus,
  showNewSegmentModal,
  showBatchModal,
  embedding,
}: SegmentAddProps) {
  const { t } = useTranslation(['billing', 'datasetDocuments'])
  const [isPlanUpgradeModalOpen, setIsPlanUpgradeModalOpen] = useState(false)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const isPlanUnavailable = deploymentEdition === 'CLOUD' && plan === undefined

  const textColor = embedding
    ? 'text-components-button-secondary-accent-text-disabled'
    : 'text-components-button-secondary-accent-text'

  const openSegmentDialog = (openDialog: () => void) => {
    if (isPlanUnavailable) return
    if (deploymentEdition === 'CLOUD' && plan === 'sandbox') {
      setIsPlanUpgradeModalOpen(true)
      return
    }

    openDialog()
  }

  if (importStatus) {
    return (
      <>
        {(importStatus === segmentImportStatus.waiting ||
          importStatus === segmentImportStatus.processing) && (
          <div className="relative me-2 inline-flex items-center overflow-hidden rounded-lg border-[0.5px] border-components-progress-bar-border bg-components-progress-bar-border px-2.5 py-2 text-components-button-secondary-accent-text shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]">
            <div
              className={cn(
                'absolute inset-s-0 top-0 z-0 h-full border-e-[1.5px] border-e-components-progress-bar-progress-highlight bg-components-progress-bar-progress',
                importStatus === segmentImportStatus.waiting ? 'w-3/12' : 'w-2/3',
              )}
            />
            <span aria-hidden className="me-1 i-ri-loader-2-line size-4 animate-spin" />
            <span className="z-10 pe-0.5 system-sm-medium">
              {t(($) => $['list.batchModal.processing'], { ns: 'datasetDocuments' })}
            </span>
          </div>
        )}
        {importStatus === segmentImportStatus.completed && (
          <div className="relative me-2 inline-flex items-center overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]">
            <div className="inline-flex items-center border-e border-e-divider-subtle px-2.5 py-2 text-text-success">
              <span
                aria-hidden
                className="me-1 i-custom-vender-solid-general-check-circle size-4"
              />
              <span className="pe-0.5 system-sm-medium">
                {t(($) => $['list.batchModal.completed'], { ns: 'datasetDocuments' })}
              </span>
            </div>
            <div className="m-1 inline-flex items-center">
              <button
                type="button"
                className="rounded-md border-none bg-transparent px-1.5 py-1 text-start system-xs-medium text-components-button-ghost-text hover:bg-components-button-ghost-bg-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                onClick={clearImportStatus}
              >
                {t(($) => $['list.batchModal.ok'], { ns: 'datasetDocuments' })}
              </button>
            </div>
            <div className="absolute inset-s-0 top-0 -z-10 size-full bg-dataset-chunk-process-success-bg opacity-40" />
          </div>
        )}
        {importStatus === segmentImportStatus.error && (
          <div className="relative me-2 inline-flex items-center overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]">
            <div className="inline-flex items-center border-e border-e-divider-subtle px-2.5 py-2 text-text-destructive">
              <span aria-hidden className="me-1 i-ri-error-warning-fill size-4" />
              <span className="pe-0.5 system-sm-medium">
                {t(($) => $['list.batchModal.error'], { ns: 'datasetDocuments' })}
              </span>
            </div>
            <div className="m-1 inline-flex items-center">
              <button
                type="button"
                className="rounded-md border-none bg-transparent px-1.5 py-1 text-start system-xs-medium text-components-button-ghost-text hover:bg-components-button-ghost-bg-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                onClick={clearImportStatus}
              >
                {t(($) => $['list.batchModal.ok'], { ns: 'datasetDocuments' })}
              </button>
            </div>
            <div className="absolute inset-s-0 top-0 -z-10 size-full bg-dataset-chunk-process-error-bg opacity-40" />
          </div>
        )}
      </>
    )
  }

  return (
    <div
      className={cn(
        'relative z-20 flex items-center rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]',
        embedding &&
          'border-components-button-secondary-border-disabled bg-components-button-secondary-bg-disabled',
      )}
    >
      <button
        type="button"
        className={`inline-flex items-center rounded-s-lg border-0 border-e border-e-divider-subtle bg-transparent px-2.5 py-2 text-start hover:bg-state-base-hover disabled:cursor-not-allowed disabled:hover:bg-transparent`}
        onClick={() => openSegmentDialog(showNewSegmentModal)}
        disabled={embedding || isPlanUnavailable}
      >
        <span aria-hidden className={cn('i-ri-add-line size-4', textColor)} />
        <span
          className={cn('ms-0.5 px-0.5 text-[13px] leading-4 font-medium capitalize', textColor)}
        >
          {t(($) => $['list.action.addButton'], { ns: 'datasetDocuments' })}
        </span>
      </button>
      <Menu>
        <MenuTrigger
          aria-label={t(($) => $['list.action.batchAdd'], { ns: 'datasetDocuments' })}
          disabled={embedding || isPlanUnavailable}
          className={cn(
            `rounded-s-none rounded-e-lg border-0 bg-transparent p-2 backdrop-blur-[5px] hover:bg-state-base-hover disabled:cursor-not-allowed disabled:bg-transparent disabled:hover:bg-transparent data-popup-open:bg-state-base-hover`,
          )}
        >
          <span aria-hidden className={cn('i-ri-arrow-down-s-line size-4', textColor)} />
        </MenuTrigger>
        <MenuContent align="end" className="min-w-30">
          <MenuItem className="system-md-regular" onClick={() => openSegmentDialog(showBatchModal)}>
            {t(($) => $['list.action.batchAdd'], { ns: 'datasetDocuments' })}
          </MenuItem>
        </MenuContent>
      </Menu>
      {isPlanUpgradeModalOpen && (
        <PlanUpgradeModal
          show
          onClose={() => setIsPlanUpgradeModalOpen(false)}
          title={t(($) => $['upgrade.addChunks.title'], { ns: 'billing' })}
          description={t(($) => $['upgrade.addChunks.description'], { ns: 'billing' })}
        />
      )}
    </div>
  )
}
