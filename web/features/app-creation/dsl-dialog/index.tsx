'use client'

import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { RefObject } from 'react'
import type { AppImportListMode } from '../use-app-import'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { matchesKeyboardEvent, useFormatForDisplay } from '@tanstack/react-hotkeys'
import { useQuery } from '@tanstack/react-query'
import { Suspense, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import AppsFull from '@/app/components/billing/apps-full-in-dialog'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { Uploader } from '@/features/dsl-import/uploader'
import { consoleQuery } from '@/service/console'
import { trackCreateApp } from '@/utils/create-app-tracking'
import DSLConfirmModal from '../dsl-version-confirm-dialog'
import { useAppImport } from '../use-app-import'
import { CreateFromDSLModalTab } from './types'

export type CreateFromDSLDialogPayload = {
  droppedFile?: File
}

type CreateFromDSLDialogProps = Pick<
  DialogProps<CreateFromDSLDialogPayload>,
  'handle' | 'open' | 'onOpenChange'
> & {
  /** The app list mode the import is for; the server rejects an app that list does not show. */
  listMode: AppImportListMode
  /** Preselects a file dropped outside the dialog; read when the dialog content mounts. */
  droppedFile?: File
}

type ImportFormValues = {
  dslUrl?: string
}

const CREATE_FROM_DSL_HOTKEY = 'Mod+Enter' satisfies HotkeyChord

export default function CreateFromDSLDialog({
  handle,
  open,
  onOpenChange,
  listMode,
  droppedFile,
}: CreateFromDSLDialogProps) {
  const appImport = useAppImport({ listMode })
  const actionsRef = useRef<DialogActions>(null)
  const browseButtonRef = useRef<HTMLButtonElement>(null)
  const formRef = useRef<HTMLFormElement>(null)

  return (
    <>
      <Dialog<CreateFromDSLDialogPayload>
        handle={handle}
        open={open}
        actionsRef={actionsRef}
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && details.reason !== 'imperative-action' && appImport.isImporting) {
            details.cancel()
            return
          }
          onOpenChange?.(nextOpen, details)
        }}
        onOpenChangeComplete={(nextOpen) => {
          if (!nextOpen) appImport.discardPendingImport()
        }}
      >
        {({ payload }) => (
          <DialogContent
            initialFocus={browseButtonRef}
            onKeyDown={(event) => {
              if (
                open === false ||
                (handle !== undefined && !handle.isOpen) ||
                event.defaultPrevented ||
                event.nativeEvent.isComposing ||
                !(event.target instanceof Node) ||
                !event.currentTarget.contains(event.target) ||
                !matchesKeyboardEvent(event.nativeEvent, CREATE_FROM_DSL_HOTKEY)
              )
                return
              event.preventDefault()
              event.stopPropagation()
              if (!event.repeat) formRef.current?.requestSubmit()
            }}
          >
            <Suspense fallback={<LoadingPlaceholder className="py-10" />}>
              <ImportSession
                appImport={appImport}
                browseButtonRef={browseButtonRef}
                formRef={formRef}
                droppedFile={payload?.droppedFile ?? droppedFile}
                onCompleted={() => actionsRef.current?.close()}
              />
            </Suspense>
          </DialogContent>
        )}
      </Dialog>
      <DSLConfirmModal {...appImport.versionConfirm} />
    </>
  )
}

function ImportSession({
  appImport,
  browseButtonRef,
  formRef,
  droppedFile,
  onCompleted,
}: {
  appImport: ReturnType<typeof useAppImport>
  browseButtonRef: RefObject<HTMLButtonElement | null>
  formRef: RefObject<HTMLFormElement | null>
  droppedFile?: File
  onCompleted: () => void
}) {
  const { t } = useTranslation(['app', 'common'])
  const formatForDisplay = useFormatForDisplay()
  const [currentFile, setCurrentFile] = useState<File | undefined>(droppedFile)
  const [currentTab, setCurrentTab] = useState<CreateFromDSLModalTab>(
    CreateFromDSLModalTab.FROM_FILE,
  )
  const { data: appQuota } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (data) => getCountQuota(data.apps),
    }),
  )
  const isPackageImport =
    currentTab === CreateFromDSLModalTab.FROM_FILE &&
    currentFile?.name.toLowerCase().endsWith('.ifpkg') === true
  // URL imports are classified by the server before applying the appropriate quota.
  const requiresAppQuota = currentTab === CreateFromDSLModalTab.FROM_FILE && !isPackageImport
  const isAppQuotaUnavailable = requiresAppQuota && appQuota === undefined
  const isAppsFull = requiresAppQuota && appQuota !== undefined && isQuotaReached(appQuota)
  const isImporting = appImport.isImporting

  const handleSubmit = async (values: ImportFormValues) => {
    if (isAppQuotaUnavailable || isAppsFull || isImporting) return

    let source: File | { mode: 'yaml-url'; yaml_url: string }
    if (currentTab === CreateFromDSLModalTab.FROM_FILE) {
      if (!currentFile) return
      source = currentFile
    } else {
      const yamlUrl = values.dslUrl?.trim()
      if (!yamlUrl) return
      source = { mode: 'yaml-url', yaml_url: yamlUrl }
    }

    await appImport.startImport(source, {
      onCompleted: (response) => {
        if (response.app_mode)
          trackCreateApp({ source: 'studio_upload', appMode: response.app_mode })
        onCompleted()
      },
    })
  }

  const handleTabChange = (value: string | number) => {
    if (value === CreateFromDSLModalTab.FROM_FILE) setCurrentTab(CreateFromDSLModalTab.FROM_FILE)
    if (value === CreateFromDSLModalTab.FROM_URL) setCurrentTab(CreateFromDSLModalTab.FROM_URL)
  }

  const createDisabled =
    isAppQuotaUnavailable ||
    isAppsFull ||
    (currentTab === CreateFromDSLModalTab.FROM_FILE && !currentFile)

  return (
    <Form<ImportFormValues> ref={formRef} className="contents" onFormSubmit={handleSubmit}>
      <DialogHeader>
        <DialogTitle>{t(($) => $.importApp, { ns: 'app' })}</DialogTitle>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={isImporting}
        />
      </DialogHeader>
      <Tabs className="contents" value={currentTab} onValueChange={handleTabChange}>
        <TabsList className="h-9 shrink-0 gap-6 border-b border-divider-subtle px-6">
          <TabsTab
            value={CreateFromDSLModalTab.FROM_FILE}
            className="h-full pt-0 pb-0"
            disabled={isImporting}
          >
            {t(($) => $.importFromFile, { ns: 'app' })}
          </TabsTab>
          <TabsTab
            value={CreateFromDSLModalTab.FROM_URL}
            className="h-full pt-0 pb-0"
            disabled={isImporting}
          >
            {t(($) => $.importFromDSLUrl, { ns: 'app' })}
          </TabsTab>
          <TabsIndicator />
        </TabsList>
        <TabsPanel value={CreateFromDSLModalTab.FROM_FILE} tabIndex={-1} render={<DialogBody />}>
          <Uploader
            importType="app"
            browseButtonRef={browseButtonRef}
            className="mt-0"
            file={currentFile}
            updateFile={setCurrentFile}
            disabled={isImporting}
          />
        </TabsPanel>
        <TabsPanel value={CreateFromDSLModalTab.FROM_URL} tabIndex={-1} render={<DialogBody />}>
          <Field name="dslUrl">
            <FieldLabel>{t(($) => $.importFromDSLUrl, { ns: 'app' })}</FieldLabel>
            <Input
              type="url"
              inputMode="url"
              autoComplete="off"
              required
              disabled={isImporting}
              placeholder={t(($) => $.importAppUrlPlaceholder, { ns: 'app' })}
            />
            <FieldError />
          </Field>
        </TabsPanel>
      </Tabs>
      {isAppsFull && (
        <div className="px-6">
          <AppsFull className="mt-0" loc="app-create-dsl" />
        </div>
      )}
      <DialogFooter>
        <DialogClose render={<Button disabled={isImporting} />}>
          {t(($) => $['newApp.Cancel'], { ns: 'app' })}
        </DialogClose>
        <Button type="submit" disabled={createDisabled} loading={isImporting} variant="primary">
          <span>{t(($) => $['operation.create'], { ns: 'common' })}</span>
          <KbdGroup>
            {formatForDisplay(CREATE_FROM_DSL_HOTKEY, { parts: true }).map((key) => (
              <Kbd key={key} color="white">
                {key}
              </Kbd>
            ))}
          </KbdGroup>
        </Button>
      </DialogFooter>
    </Form>
  )
}
