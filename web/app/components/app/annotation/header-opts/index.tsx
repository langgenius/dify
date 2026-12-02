'use client'
import type { Annotation } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { FC, RefObject } from 'react'
import { AlertDialog } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuSubmenu,
  MenuSubmenuTrigger,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { noop, useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { jsonToCSV } from 'react-papaparse'
import { useLocale } from '#i18n'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { canManageDowngradeBilling } from '@/features/subscription-downgrade/upgrade-permission'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { LanguagesSupported } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { downloadBlob } from '@/utils/download'
import AddAnnotationDialog from '../add-annotation-modal'
import BatchAddModal from '../batch-add-annotation-modal'
import { ClearAllAnnotationsConfirmContent } from '../clear-all-annotations-confirm-modal'

const CSV_HEADER_QA_EN = ['Question', 'Answer']
const CSV_HEADER_QA_CN = ['问题', '答案']

type Props = Readonly<{
  appId: string
  onAdded: () => void
}>

type OperationsMenuProps = {
  list: Annotation[]
  creationRestricted: boolean
  onBulkImport: () => void
  onClearAll: () => void
  onExportJsonl: () => void
}

const buildAnnotationJsonlRecords = (list: Annotation[]) =>
  list.map((item) => {
    return `{"messages": [{"role": "system", "content": ""}, {"role": "user", "content": ${JSON.stringify(item.question ?? '')}}, {"role": "assistant", "content": ${JSON.stringify(item.answer ?? '')}}]}`
  })

const downloadAnnotationJsonl = (list: Annotation[], locale: string) => {
  const content = buildAnnotationJsonlRecords(list).join('\n')
  const file = new Blob([content], { type: 'application/jsonl' })
  downloadBlob({ data: file, fileName: `annotations-${locale}.jsonl` })
}

const downloadAnnotationCsv = (list: Annotation[], locale: string) => {
  const content = jsonToCSV([
    locale !== LanguagesSupported[1] ? CSV_HEADER_QA_EN : CSV_HEADER_QA_CN,
    ...list.map((item) => [item.question ?? '', item.answer ?? '']),
  ])
  const file = new Blob([`\uFEFF${content}`], { type: 'text/csv;charset=utf-8;' })
  downloadBlob({ data: file, fileName: `annotations-${locale}.csv` })
}

const OperationsMenu: FC<OperationsMenuProps> = ({
  list,
  creationRestricted,
  onBulkImport,
  onClearAll,
  onExportJsonl,
}) => {
  const { t } = useTranslation(['appAnnotation'])
  const locale = useLocale()
  const annotationUnavailable = list.length === 0

  return (
    <>
      <MenuItem aria-haspopup="dialog" className="gap-2" onClick={onBulkImport}>
        <span
          aria-hidden
          className={cn(
            'size-4 shrink-0 text-text-tertiary',
            creationRestricted ? 'i-ri-lock-line' : 'i-custom-vender-line-files-file-plus-02',
          )}
        />
        {t(($) => $['table.header.bulkImport'], { ns: 'appAnnotation' })}
      </MenuItem>
      <MenuSubmenu>
        <MenuSubmenuTrigger className="gap-2">
          <span
            aria-hidden
            className="i-custom-vender-line-files-file-download-02 size-4 shrink-0 text-text-tertiary"
          />
          {t(($) => $['table.header.bulkExport'], { ns: 'appAnnotation' })}
        </MenuSubmenuTrigger>
        <MenuContent side="left" className="min-w-25">
          <MenuItem
            disabled={annotationUnavailable}
            onClick={() => {
              downloadAnnotationCsv(list, locale)
            }}
          >
            CSV
          </MenuItem>
          <MenuItem
            disabled={annotationUnavailable}
            onClick={() => {
              onExportJsonl()
            }}
          >
            JSONL
          </MenuItem>
        </MenuContent>
      </MenuSubmenu>
      <MenuItem
        variant="destructive"
        className="gap-2"
        onClick={() => {
          onClearAll()
        }}
      >
        <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
        {t(($) => $['table.header.clearAll'], { ns: 'appAnnotation' })}
      </MenuItem>
    </>
  )
}

function AnnotationCreationLimitDialog({
  handle,
  finalFocus,
}: {
  handle: DialogHandle
  finalFocus: RefObject<HTMLElement | null>
}) {
  const { t } = useTranslation(['billing'])
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const canUpgrade = deploymentEdition === 'CLOUD' && canManageDowngradeBilling(isWorkspaceManager)

  return (
    <PlanLimitDialog
      handle={handle}
      finalFocus={finalFocus}
      title={t(($) => $['planLimit.annotationTitle'])}
      description={
        canUpgrade
          ? t(($) => $['planLimit.annotationUpgradeDescription'])
          : t(($) => $['planLimit.annotationContactAdminDescription'])
      }
      upgradeLabelKey={canUpgrade ? undefined : null}
    />
  )
}

const HeaderOptions: FC<Props> = ({ appId, onAdded }) => {
  const { t } = useTranslation(['appAnnotation', 'common'])
  const locale = useLocale()
  const creationRestricted =
    subscriptionDowngradePreview.enabled &&
    subscriptionDowngradePreview.hideAnnotationCreation === true
  const [creationLimitDialog] = useState(() => createDialogHandle())
  const creationLimitReturnFocusRef = useRef<HTMLElement>(null)
  const moreMenuTriggerRef = useRef<HTMLButtonElement>(null)
  // The export menu is enabled only when there is something to export, so the full list
  // stays loaded; annotation changes refresh it through the annotations key.
  const { data: list = [] } = useQuery(
    consoleQuery.apps.byAppId.annotations.export.get.queryOptions({
      input: { params: { app_id: appId } },
      // Exports must include changes made outside this client, so reload on every visit.
      staleTime: 0,
      select: (data) => data.data,
    }),
  )

  const [showBulkImportModal, setShowBulkImportModal] = useState(false)
  const [showClearConfirm, setShowClearConfirm] = useState(false)
  const clearAllMutation = useMutation(
    consoleQuery.apps.byAppId.annotations.delete.mutationOptions({
      onSuccess: () => {
        onAdded()
        setShowClearConfirm(false)
      },
    }),
  )
  const handleShowBulkImportModal = React.useCallback(() => {
    if (creationRestricted) {
      creationLimitReturnFocusRef.current = moreMenuTriggerRef.current
      creationLimitDialog.open(null)
      return
    }
    setShowBulkImportModal(true)
  }, [creationLimitDialog, creationRestricted])
  const handleClearAll = React.useCallback(() => {
    setShowClearConfirm(true)
  }, [])
  const handleExportJsonl = React.useCallback(() => {
    downloadAnnotationJsonl(list, locale)
  }, [list, locale])

  return (
    <div className="flex space-x-2">
      {creationRestricted ? (
        <DialogTrigger
          handle={creationLimitDialog}
          render={<Button variant="primary" />}
          onClick={(event) => {
            creationLimitReturnFocusRef.current = event.currentTarget
          }}
        >
          <span aria-hidden className="i-ri-lock-line size-4 shrink-0" />
          {t(($) => $['table.header.addAnnotation'], { ns: 'appAnnotation' })}
        </DialogTrigger>
      ) : (
        // A new annotation refreshes the list and export through its cache policy.
        <AddAnnotationDialog appId={appId} onAdded={noop} />
      )}
      <Menu modal={false}>
        <MenuTrigger
          ref={moreMenuTriggerRef}
          aria-label={t(($) => $['operation.more'], { ns: 'common' })}
          className="me-0 box-border inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg p-0 text-components-button-secondary-text shadow-xs backdrop-blur-[5px] hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover data-popup-open:border-components-button-secondary-border-hover data-popup-open:bg-components-button-secondary-bg-hover"
        >
          <span aria-hidden className="i-ri-more-fill size-4" />
        </MenuTrigger>
        <MenuContent align="end" className="w-38.75">
          <OperationsMenu
            list={list}
            creationRestricted={creationRestricted}
            onBulkImport={handleShowBulkImportModal}
            onClearAll={handleClearAll}
            onExportJsonl={handleExportJsonl}
          />
        </MenuContent>
      </Menu>
      {creationRestricted && (
        <AnnotationCreationLimitDialog
          handle={creationLimitDialog}
          finalFocus={creationLimitReturnFocusRef}
        />
      )}
      {!creationRestricted && showBulkImportModal && (
        <BatchAddModal
          appId={appId}
          isShow={showBulkImportModal}
          onCancel={() => setShowBulkImportModal(false)}
          onAdded={onAdded}
        />
      )}
      <AlertDialog
        open={showClearConfirm}
        onOpenChange={(open, details) => {
          if (!open && clearAllMutation.isPending) {
            details.cancel()
            return
          }
          setShowClearConfirm(open)
        }}
      >
        <ClearAllAnnotationsConfirmContent
          isPending={clearAllMutation.isPending}
          onConfirm={() => clearAllMutation.mutate({ params: { app_id: appId } })}
        />
      </AlertDialog>
    </div>
  )
}
export default React.memo(HeaderOptions)
