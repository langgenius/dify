'use client'

import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { DocumentMetadataField, DocumentMetadataType } from './editor-model'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createDialogHandle,
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { knowledgeFsMetadataFieldsQueryOptions } from '@/service/knowledge-fs/metadata'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { documentMetadataAtom, documentsKnowledgeSpaceIdAtom } from '../state/inputs'
import { denyDocumentWriteAtom, documentCanReadAtom, documentCanWriteAtom } from '../state/runtime'
import { DocumentMetadataCreateForm } from './create-form'
import { documentMetadataNameError } from './editor-model'

const metadataTypeIconClass: Record<DocumentMetadataType, string> = {
  number: 'i-ri-hashtag',
  string: 'i-ri-text-snippet',
  time: 'i-ri-time-line',
}
// Requests report failures once through useMetadataFieldMutation, including server messages.
const noErrorToast = { meta: { errorToast: false as const } }

function useMetadataFields() {
  const knowledgeSpaceId = useAtomValueRawSync(documentsKnowledgeSpaceIdAtom)
  return useQuery({
    ...knowledgeFsMetadataFieldsQueryOptions(knowledgeSpaceId),
    // The drawer renders a failed field list inline.
    meta: { errorToast: false },
  })
}

function useMetadataFieldMutation() {
  const { t } = useTranslation(['knowledgeSpace', 'dataset', 'common'])
  const knowledgeSpaceId = useAtomValueRawSync(documentsKnowledgeSpaceIdAtom)
  const canWrite = useAtomValueRawSync(documentCanWriteAtom)
  const denyWrite = useSetAtom(denyDocumentWriteAtom)
  const metadata = consoleQuery.knowledgeFs.spaces.byControlSpaceId.metadata
  const createField = useMutation(metadata.post.mutationOptions(noErrorToast))
  const renameField = useMutation(metadata.byFieldId.patch.mutationOptions(noErrorToast))
  const deleteField = useMutation(metadata.byFieldId.delete.mutationOptions(noErrorToast))
  const isPending = createField.isPending || renameField.isPending || deleteField.isPending
  const fieldMutations = {
    create: createField.mutateAsync,
    rename: renameField.mutateAsync,
    remove: deleteField.mutateAsync,
  }
  const mutate = useCallback(
    async (mutation: () => Promise<unknown>) => {
      if (!canWrite || isPending) return false
      try {
        // Resolves once the policy has refreshed the field list and the documents.
        await mutation()
        return true
      } catch (error) {
        if (getHttpErrorStatus(error) === 403) void denyWrite()
        else
          toast.error(
            getHttpErrorStatus(error) !== undefined && error instanceof Error
              ? error.message
              : t(($) => $['settings.saveFailed'], { ns: 'knowledgeSpace' }),
          )
        return false
      }
    },
    [canWrite, denyWrite, isPending, t],
  )

  return { canWrite, fieldMutations, knowledgeSpaceId, mutate, pending: isPending }
}

function CreateMetadataPopover({
  catalogUnavailable,
  fields,
}: {
  catalogUnavailable: boolean
  fields: DocumentMetadataField[]
}) {
  const { t } = useTranslation(['dataset', 'common'])
  const actionsRef = useRef<PopoverActions>(null)
  const { canWrite, fieldMutations, knowledgeSpaceId, mutate, pending } = useMetadataFieldMutation()
  // DocumentMetadataCreateForm validates the name against the same fields before submitting.
  const createMetadata = (name: string, type: DocumentMetadataType) =>
    mutate(() =>
      fieldMutations.create({
        body: { name, type },
        params: { control_space_id: knowledgeSpaceId },
      }),
    )

  return (
    <Popover actionsRef={actionsRef}>
      <PopoverTrigger
        render={
          <Button
            variant="primary"
            className="mt-3"
            disabled={!canWrite || pending || catalogUnavailable}
          >
            <span aria-hidden className="me-1 i-ri-add-line size-4" />
            {t(($) => $['metadata.datasetMetadata.addMetaData'], { ns: 'dataset' })}
          </Button>
        }
      />
      <PopoverContent
        side="left"
        align="start"
        sideOffset={20}
        alignOffset={-38}
        className="w-[320px]"
      >
        <DocumentMetadataCreateForm
          fields={fields}
          pending={pending}
          onClose={() => actionsRef.current?.close()}
          onCreate={createMetadata}
        />
      </PopoverContent>
    </Popover>
  )
}

function RenameMetadataForm({
  busy,
  field,
  fields,
  onRename,
}: {
  busy: boolean
  field: DocumentMetadataField
  fields: DocumentMetadataField[]
  onRename: (field: DocumentMetadataField, nextName: string) => Promise<void>
}) {
  const { t } = useTranslation(['dataset', 'common'])
  const [name, setName] = useState(field.name)
  const [nameSubmitted, setNameSubmitted] = useState(false)
  const nameInputRef = useRef<HTMLInputElement>(null)
  const nameErrorKind = documentMetadataNameError(name.trim(), fields, field.name)
  const nameError =
    nameSubmitted && nameErrorKind
      ? t(($) => $[`metadata.checkName.${nameErrorKind}`], { max: 255, ns: 'dataset' })
      : undefined

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (busy) return
        setNameSubmitted(true)
        if (nameErrorKind) {
          nameInputRef.current?.focus()
          return
        }
        void onRename(field, name.trim())
      }}
    >
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['metadata.datasetMetadata.rename'], { ns: 'dataset' })}
        </DialogTitle>
      </DialogHeader>
      <DialogBody>
        <Field name="name" disabled={busy} invalid={Boolean(nameError)}>
          <FieldLabel className="py-1 system-sm-semibold text-text-secondary">
            {t(($) => $['metadata.datasetMetadata.name'], { ns: 'dataset' })}
          </FieldLabel>
          <Input
            ref={nameInputRef}
            autoComplete="off"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t(($) => $['metadata.datasetMetadata.namePlaceholder'], {
              ns: 'dataset',
            })}
          />
          {nameError && <FieldError match>{nameError}</FieldError>}
        </Field>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button disabled={busy} />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button loading={busy} type="submit" variant="primary">
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </DialogFooter>
    </form>
  )
}

function MetadataItem({
  canEdit,
  field,
  onDelete,
  onRename,
}: {
  canEdit: boolean
  field: DocumentMetadataField
  onDelete: () => void
  onRename: () => void
}) {
  const { t } = useTranslation(['dataset', 'common'])

  return (
    <div
      className={cn(
        canEdit && 'hover:shadow-xs',
        'rounded-md border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg has-[[data-metadata-delete]:hover]:border-state-destructive-border has-[[data-metadata-delete]:hover]:bg-state-destructive-hover',
      )}
    >
      <div className="flex h-8 items-center justify-between px-2">
        <div className="flex h-full min-w-0 items-center space-x-1 text-text-tertiary">
          <span
            className={cn(metadataTypeIconClass[field.type], 'size-4 shrink-0')}
            aria-hidden="true"
          />
          <div className="max-w-62.5 truncate system-sm-medium text-text-primary">{field.name}</div>
          <div className="shrink-0 system-xs-regular">
            {t(($) => $[`metadata.type.${field.type}`], { ns: 'dataset' })}
          </div>
        </div>
        <div className="ms-2 shrink-0 system-xs-regular text-text-tertiary">
          {t(($) => $['metadata.datasetMetadata.values'], {
            ns: 'dataset',
            num: field.count,
          })}
        </div>
        {canEdit && (
          <div className="ms-2 flex shrink-0 items-center space-x-1 text-text-tertiary">
            <IconButton
              size="md"
              aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
              onClick={onRename}
            >
              <span className="i-ri-edit-line size-4" aria-hidden="true" />
            </IconButton>
            <IconButton
              size="md"
              tone="destructive"
              data-metadata-delete=""
              aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
              onClick={onDelete}
            >
              <span className="i-ri-delete-bin-line size-4" aria-hidden="true" />
            </IconButton>
          </div>
        )}
      </div>
    </div>
  )
}

function DocumentMetadataDrawerBody() {
  const { t } = useTranslation(['dataset', 'common', 'knowledgeCitation'])
  const describeRequestError = useRequestErrorDescriber()
  const metadataFieldsQuery = useMetadataFields()
  const fields = metadataFieldsQuery.data ?? []
  const catalogUnavailable = Boolean(
    metadataFieldsQuery.isPending || metadataFieldsQuery.isFetching || metadataFieldsQuery.error,
  )
  const {
    canWrite: canEdit,
    fieldMutations,
    knowledgeSpaceId,
    mutate,
    pending: busy,
  } = useMetadataFieldMutation()
  const [renameDialog] = useState(() => createDialogHandle<DocumentMetadataField>())
  const [deleteDialog] = useState(() => createAlertDialogHandle<DocumentMetadataField>())

  const renameMetadata = async (field: DocumentMetadataField, nextName: string) => {
    const saved =
      nextName === field.name ||
      (await mutate(() =>
        fieldMutations.rename({
          body: { expectedRowVersion: field.rowVersion, name: nextName },
          params: { control_space_id: knowledgeSpaceId, field_id: field.id },
        }),
      ))
    if (saved) renameDialog.close()
  }

  const deleteMetadata = async (field: DocumentMetadataField) => {
    const deleted = await mutate(() =>
      fieldMutations.remove({
        params: { control_space_id: knowledgeSpaceId, field_id: field.id },
        query: { expectedRowVersion: field.rowVersion },
      }),
    )
    if (deleted) deleteDialog.close()
  }

  return (
    <>
      <div className="flex shrink-0 justify-between px-4 pt-6 pb-4">
        <DrawerTitle className="text-lg/6 font-medium text-text-primary">
          {t(($) => $['metadata.metadata'], { ns: 'dataset' })}
        </DrawerTitle>
        <DrawerClose
          render={
            <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} size="lg">
              <span aria-hidden className="i-ri-close-line size-5" />
            </IconButton>
          }
        />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        <div className="system-sm-regular text-text-tertiary">
          {t(($) => $['metadata.datasetMetadata.description'], { ns: 'dataset' })}
        </div>
        <CreateMetadataPopover catalogUnavailable={catalogUnavailable} fields={fields} />

        {metadataFieldsQuery.error && !metadataFieldsQuery.isFetching && (
          <div className="mt-3 flex items-center justify-between gap-2 rounded-lg bg-background-section-burn px-3 py-2">
            <span className="min-w-0 system-xs-regular text-text-tertiary">
              {describeRequestError(
                metadataFieldsQuery.error,
                t(($) => $.documentLoadErrorDescription, {
                  ns: 'knowledgeCitation',
                }),
              )}
            </span>
            <Button
              className="shrink-0"
              onClick={() => void metadataFieldsQuery.refetch()}
              size="sm"
              variant="ghost"
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}

        <div className="mt-3 space-y-1">
          {fields.map((field) => (
            <MetadataItem
              key={field.id}
              canEdit={canEdit}
              field={field}
              onDelete={() => deleteDialog.openWithPayload(field)}
              onRename={() => renameDialog.openWithPayload(field)}
            />
          ))}
        </div>
      </div>

      <Dialog
        handle={renameDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && busy) details.cancel()
        }}
      >
        {({ payload }) => (
          <DialogContent>
            {payload && (
              <RenameMetadataForm
                busy={busy}
                field={payload}
                fields={fields}
                onRename={renameMetadata}
              />
            )}
          </DialogContent>
        )}
      </Dialog>

      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && busy) details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['metadata.datasetMetadata.deleteTitle'], { ns: 'dataset' })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t(($) => $['metadata.datasetMetadata.deleteContent'], {
                  ns: 'dataset',
                  name: payload?.name ?? '',
                })}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={busy}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                loading={busy}
                onClick={() => {
                  if (payload) void deleteMetadata(payload)
                }}
              >
                {t(($) => $['operation.confirm'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}

export function DocumentMetadataDrawer() {
  const canRead = useAtomValueRawSync(documentCanReadAtom)
  const metadataRequest = useAtomValueRawSync(documentMetadataAtom)
  const setMetadataRequest = useSetAtom(documentMetadataAtom)
  const open = metadataRequest === '1' && canRead

  return (
    <Drawer
      open={open}
      modal
      swipeDirection="right"
      onOpenChange={(nextOpen) => void setMetadataRequest(nextOpen ? '1' : null)}
    >
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerViewport>
          <DrawerPopup className="data-[swipe-direction=right]:top-2 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-[calc(100dvh-16px)] data-[swipe-direction=right]:w-full data-[swipe-direction=right]:max-w-105">
            <DrawerContent>
              <DocumentMetadataDrawerBody />
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
