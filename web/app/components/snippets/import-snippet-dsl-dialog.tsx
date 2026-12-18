'use client'

import type { SnippetImportResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { MouseEventHandler } from 'react'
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
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Input } from '@langgenius/dify-ui/input'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getImportedToolGraph } from '@/app/components/workflow/nodes/tool/authorization-config'
import { importedSnippetDraft } from '@/app/components/workflow/utils/imported-draft'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { Uploader } from '@/features/dsl-import/uploader'
import { useRouter } from '@/next/navigation'
import { consoleClient, consoleQuery } from '@/service/console'
import { fetchSnippetDraftWorkflow } from '@/service/snippet-queries'
import { canCreateAndModifySnippets } from './utils/permission'

type ImportSnippetDSLDialogProps = {
  isOpen: boolean
  onClose: () => void
}

const ImportSnippetDSLDialogTab = {
  FromFile: 'from-file',
  FromUrl: 'from-url',
} as const

type ImportSnippetDSLDialogTab =
  (typeof ImportSnippetDSLDialogTab)[keyof typeof ImportSnippetDSLDialogTab]

const SnippetImportStatus = {
  Completed: 'completed',
  CompletedWithWarnings: 'completed-with-warnings',
  Failed: 'failed',
  Pending: 'pending',
} as const

const isImportComplete = (response: SnippetImportResponse) =>
  response.status === SnippetImportStatus.Completed ||
  response.status === SnippetImportStatus.CompletedWithWarnings

async function resetImportedToolAuthorization(response: SnippetImportResponse) {
  const snippetId = response.snippet_id
  if (!isImportComplete(response) || !snippetId) return

  try {
    const draft = await fetchSnippetDraftWorkflow(snippetId)
    if (!draft) return
    const graph = getImportedToolGraph(draft.graph, 'snippet')
    if (graph === draft.graph) {
      importedSnippetDraft.prepare(snippetId, draft)
      return
    }

    const saved = await consoleClient.snippets.bySnippetId.workflows.draft.post({
      params: { snippet_id: snippetId },
      body: { graph, hash: draft.hash, input_fields: draft.input_fields },
    })
    importedSnippetDraft.prepare(snippetId, {
      ...draft,
      graph,
      hash: saved.hash,
      updated_at: saved.updated_at,
    })
  } catch (error) {
    // The snippet already exists. Keep the editor navigation so a retry cannot duplicate it.
    reportRequestError(error)
  }
}

function SnippetDSLConfirmDialog({
  open = true,
  versions = { importedVersion: '', systemVersion: '' },
  confirmDisabled = false,
  onCancel,
  onConfirm,
}: {
  open?: boolean
  versions?: { importedVersion: string; systemVersion: string }
  confirmDisabled?: boolean
  onCancel: () => void
  onConfirm: MouseEventHandler
}) {
  const { t } = useTranslation(['common', 'snippet'])

  return (
    <AlertDialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onCancel()
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t(($) => $.dslVersionMismatchTitle, { ns: 'snippet' })}
          </AlertDialogTitle>
          <AlertDialogDescription render={<div />}>
            <div>{t(($) => $.dslVersionMismatchDescription, { ns: 'snippet' })}</div>
            <div>{t(($) => $.dslVersionMismatchQuestion, { ns: 'snippet' })}</div>
            <br />
            <div>
              {t(($) => $.importedDSLVersion, { ns: 'snippet' })}
              <span className="system-md-medium">{versions.importedVersion}</span>
            </div>
            <div>
              {t(($) => $.currentDSLVersion, { ns: 'snippet' })}
              <span className="system-md-medium">{versions.systemVersion}</span>
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancelButton>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton tone="default" onClick={onConfirm} disabled={confirmDisabled}>
            {t(($) => $['operation.confirm'], { ns: 'common' })}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function ImportSnippetDSLDialog({ isOpen, onClose }: ImportSnippetDSLDialogProps) {
  const { t } = useTranslation(['common', 'snippet'])
  const { push } = useRouter()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateAndModifySnippet = canCreateAndModifySnippets(workspacePermissionKeys)
  const { mutateAsync: confirmSnippetImport, isPending: isConfirmingImport } = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.imports.byImportId.confirm.post.mutationOptions(
      { meta: { errorToast: false }, onSuccess: resetImportedToolAuthorization },
    ),
  )
  const [showConfirmModal, setShowConfirmModal] = useState(false)
  const [versions, setVersions] = useState<{ importedVersion: string; systemVersion: string }>()
  const [importId, setImportId] = useState<string>()
  const sessionIdRef = useRef(0)

  const invalidateSession = useCallback(() => {
    sessionIdRef.current += 1
  }, [])

  const getSessionId = useCallback(() => sessionIdRef.current, [])

  const handleClose = useCallback(() => {
    invalidateSession()
    setShowConfirmModal(false)
    setVersions(undefined)
    setImportId(undefined)
    onClose()
  }, [invalidateSession, onClose])

  const handleImportResponse = useCallback(
    (response: SnippetImportResponse, sessionId: number) => {
      if (sessionId !== sessionIdRef.current) return

      if (isImportComplete(response)) {
        handleClose()
        if (response.snippet_id) push(`/snippets/${response.snippet_id}/orchestrate`)
        return
      }

      if (response.status === SnippetImportStatus.Pending) {
        setVersions({
          importedVersion: response.imported_dsl_version ?? '',
          systemVersion: response.current_dsl_version ?? '',
        })
        setImportId(response.id)
        setShowConfirmModal(true)
        return
      }

      if (response.error) toast.error(response.error)
    },
    [handleClose, push],
  )

  const handleConfirmImport: MouseEventHandler = useCallback(async () => {
    if (!canCreateAndModifySnippet || !importId) return

    const sessionId = sessionIdRef.current

    try {
      const response = await confirmSnippetImport({
        params: { import_id: importId },
      })
      handleImportResponse(response, sessionId)
    } catch (error) {
      if (sessionId !== sessionIdRef.current) return
      toast.error(
        error instanceof Error ? error.message : t(($) => $['api.actionFailed'], { ns: 'common' }),
      )
    }
  }, [canCreateAndModifySnippet, confirmSnippetImport, handleImportResponse, importId, t])

  return (
    <>
      <Dialog open={isOpen} onOpenChange={(open) => !open && !showConfirmModal && handleClose()}>
        <DialogContent className="w-120">
          <ImportSnippetDSLDialogContent
            canCreateAndModifySnippet={canCreateAndModifySnippet}
            isConfirmingImport={isConfirmingImport}
            getSessionId={getSessionId}
            onClose={handleClose}
            onImportResponse={handleImportResponse}
            onSessionInvalidate={invalidateSession}
          />
        </DialogContent>
      </Dialog>
      <SnippetDSLConfirmDialog
        open={showConfirmModal}
        versions={versions}
        confirmDisabled={isConfirmingImport || !canCreateAndModifySnippet}
        onCancel={() => setShowConfirmModal(false)}
        onConfirm={handleConfirmImport}
      />
    </>
  )
}

function ImportSnippetDSLDialogContent({
  canCreateAndModifySnippet,
  isConfirmingImport,
  getSessionId,
  onClose,
  onImportResponse,
  onSessionInvalidate,
}: {
  canCreateAndModifySnippet: boolean
  isConfirmingImport: boolean
  getSessionId: () => number
  onClose: () => void
  onImportResponse: (response: SnippetImportResponse, sessionId: number) => void
  onSessionInvalidate: () => void
}) {
  const dslUrlInputId = useId()
  const { t } = useTranslation(['common', 'snippet'])
  const { mutateAsync: importSnippet, isPending: isImporting } = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.imports.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: resetImportedToolAuthorization,
    }),
  )
  const [currentTab, setCurrentTab] = useState<ImportSnippetDSLDialogTab>(
    ImportSnippetDSLDialogTab.FromFile,
  )
  const [currentFile, setCurrentFile] = useState<File>()
  const [fileContent, setFileContent] = useState('')
  const [dslUrl, setDslUrl] = useState('')

  useEffect(() => {
    return () => {
      onSessionInvalidate()
    }
  }, [onSessionInvalidate])

  const readFile = useCallback((file: File) => {
    const reader = new FileReader()
    reader.onload = (event) => {
      const result = event.target?.result
      setFileContent(typeof result === 'string' ? result : '')
    }
    reader.readAsText(file)
  }, [])

  const handleFileChange = useCallback(
    (file?: File) => {
      setCurrentFile(file)
      if (file) readFile(file)
      else setFileContent('')
    },
    [readFile],
  )

  const handleImport = useCallback(async () => {
    if (!canCreateAndModifySnippet) return

    const sessionId = getSessionId()

    try {
      const response = await importSnippet({
        body: {
          mode: currentTab === ImportSnippetDSLDialogTab.FromFile ? 'yaml-content' : 'yaml-url',
          yaml_content: currentTab === ImportSnippetDSLDialogTab.FromFile ? fileContent : undefined,
          yaml_url: currentTab === ImportSnippetDSLDialogTab.FromUrl ? dslUrl : undefined,
        },
      })

      onImportResponse(response, sessionId)
    } catch (error) {
      if (sessionId !== getSessionId()) return
      toast.error(
        error instanceof Error ? error.message : t(($) => $['api.actionFailed'], { ns: 'common' }),
      )
    }
  }, [
    t,
    canCreateAndModifySnippet,
    currentTab,
    dslUrl,
    fileContent,
    getSessionId,
    onImportResponse,
    importSnippet,
  ])

  const handleTabChange = (value: string | number) => {
    if (value === ImportSnippetDSLDialogTab.FromFile)
      setCurrentTab(ImportSnippetDSLDialogTab.FromFile)
    if (value === ImportSnippetDSLDialogTab.FromUrl)
      setCurrentTab(ImportSnippetDSLDialogTab.FromUrl)
  }

  const isSubmitting = isImporting || isConfirmingImport
  const importDisabled =
    !canCreateAndModifySnippet ||
    (currentTab === ImportSnippetDSLDialogTab.FromFile && !currentFile) ||
    (currentTab === ImportSnippetDSLDialogTab.FromUrl && !dslUrl.trim())

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $.importDialogTitle, { ns: 'snippet' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <form
        className="contents"
        onSubmit={(event) => {
          event.preventDefault()
          if (importDisabled || isSubmitting) return
          void handleImport()
        }}
      >
        <Tabs className="contents" value={currentTab} onValueChange={handleTabChange}>
          <TabsList
            aria-label={t(($) => $.importDialogTitle, { ns: 'snippet' })}
            className="h-9 shrink-0 gap-6 border-b border-divider-subtle px-6"
          >
            <TabsTab
              value={ImportSnippetDSLDialogTab.FromFile}
              className="h-full pt-0 pb-0"
              disabled={isSubmitting}
            >
              {t(($) => $.importFromDSLFile, { ns: 'snippet' })}
            </TabsTab>
            <TabsTab
              value={ImportSnippetDSLDialogTab.FromUrl}
              className="h-full pt-0 pb-0"
              disabled={isSubmitting}
            >
              {t(($) => $.importFromDSLUrl, { ns: 'snippet' })}
            </TabsTab>
            <TabsIndicator />
          </TabsList>
          <TabsPanel
            value={ImportSnippetDSLDialogTab.FromFile}
            tabIndex={-1}
            render={<DialogBody />}
          >
            <Uploader className="mt-0" file={currentFile} updateFile={handleFileChange} />
          </TabsPanel>
          <TabsPanel
            value={ImportSnippetDSLDialogTab.FromUrl}
            tabIndex={-1}
            render={<DialogBody />}
          >
            <label
              htmlFor={dslUrlInputId}
              className="mb-1 block system-md-semibold text-text-secondary"
            >
              DSL URL
            </label>
            <Input
              id={dslUrlInputId}
              placeholder={t(($) => $.importFromDSLUrlPlaceholder, { ns: 'snippet' })}
              value={dslUrl}
              onChange={(event) => setDslUrl(event.target.value)}
            />
          </TabsPanel>
        </Tabs>
        <DialogFooter>
          <Button disabled={isSubmitting} onClick={onClose}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
          <Button disabled={importDisabled} loading={isSubmitting} type="submit" variant="primary">
            {t(($) => $['operation.create'], { ns: 'common' })}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

export default ImportSnippetDSLDialog
