import type { KnowledgeFsGoldenQuestionResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { GoldenQuestionDraft, GoldenQuestionEvidenceOption } from './types'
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
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Menu, MenuContent, MenuItem, MenuSeparator } from '@langgenius/dify-ui/menu'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useInfiniteQuery, useIsMutating, useMutation } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient, consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { useKnowledgeSpace, useKnowledgeSpacePermission } from '../space/context'
import { GoldenQuestionDialogContent } from './golden-question-dialog'
import { GoldenQuestionImportDialogContent } from './golden-question-import-dialog'
import {
  emptyGoldenQuestionDraft,
  formatQualityUpdatedAt,
  goldenQuestionPayload,
  qualityPageSize,
  visibleQualityTags,
} from './quality-model'
import { QualityRowMenuTrigger } from './quality-row-menu-trigger'

type GoldenQuestionsPanelProps = {
  actionSlot: HTMLDivElement | null
}

type GoldenQuestionDialogState =
  | { mode: 'create'; value: GoldenQuestionDraft }
  | {
      id: string
      mode: 'edit'
      value: GoldenQuestionDraft
    }

function GoldenStatus({
  status,
  reason,
}: {
  status: KnowledgeFsGoldenQuestionResponse['status']
  reason: KnowledgeFsGoldenQuestionResponse['status_reason']
}) {
  const { t } = useTranslation(['knowledgeQuality'])
  const labelId = useId()
  return (
    <div className="flex min-w-0 items-center gap-1">
      <span
        id={labelId}
        className={cn(
          'inline-flex w-fit items-center rounded-md px-1.5 py-0.5 system-2xs-medium-uppercase',
          status === 'active' && 'bg-state-success-hover text-text-success',
          (status === 'draft' || status === 'paused') && 'bg-state-warning-hover text-text-warning',
          status === 'stale' && 'bg-state-destructive-hover text-text-destructive',
        )}
      >
        {t(($) => $[`qualityPage.goldenStatus.${status}`], { ns: 'knowledgeQuality' })}
      </span>
      {reason && (
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} />
          <InfotipContent aria-labelledby={labelId} className="max-w-72">
            {t(($) => $[`qualityPage.goldenStatusReason.${reason}`], { ns: 'knowledgeQuality' })}
          </InfotipContent>
        </Infotip>
      )}
    </div>
  )
}

function GoldenAnnotation({ annotation }: { annotation: string }) {
  if (!annotation.trim()) return <span className="system-xs-regular text-text-tertiary">—</span>
  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        render={
          <button
            type="button"
            className="block w-fit max-w-full min-w-0 truncate text-start system-xs-regular text-text-secondary"
          >
            {annotation}
          </button>
        }
      />
      <PopoverContent side="top" className="max-w-67 px-3 py-2">
        <p className="system-xs-regular wrap-break-word text-text-tertiary">{annotation}</p>
      </PopoverContent>
    </Popover>
  )
}

function GoldenQuestionEditorContent({
  onClose,
  onPendingChange,
  session,
}: {
  onClose: () => void
  onPendingChange: (pending: boolean) => void
  session: GoldenQuestionDialogState
}) {
  const { t } = useTranslation(['dataset', 'knowledgeQuality'])
  const { space } = useKnowledgeSpace()
  const knowledgeSpaceId = space.control_space_id
  const [error, setError] = useState<string>()
  const [submitting, setSubmitting] = useState(false)
  const [evidenceOptions, setEvidenceOptions] = useState<GoldenQuestionEvidenceOption[]>([])
  const createMutation = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const updateMutation = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.byQuestionId.patch.mutationOptions(
      {
        meta: { errorToast: false },
      },
    ),
  )

  useEffect(() => {
    if (session.mode !== 'edit' || session.value.expectedEvidenceIds.length === 0) return
    let active = true
    void consoleClient.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.evidenceMatches
      .post({
        body: { node_ids: session.value.expectedEvidenceIds },
        params: { control_space_id: knowledgeSpaceId },
      })
      .then((response) => {
        if (active) setEvidenceOptions(response.candidates)
      })
      .catch((fetchError) => {
        if (active) reportRequestError(fetchError)
      })
    return () => {
      active = false
    }
  }, [knowledgeSpaceId, session])

  const submit = async (draft: GoldenQuestionDraft) => {
    setError(undefined)
    setSubmitting(true)
    onPendingChange(true)
    try {
      if (session.mode === 'edit') {
        await updateMutation.mutateAsync({
          body: goldenQuestionPayload(draft),
          params: { control_space_id: knowledgeSpaceId, question_id: session.id },
        })
        toast.success(t(($) => $['qualityPage.updatedToast'], { ns: 'knowledgeQuality' }))
      } else {
        await createMutation.mutateAsync({
          body: goldenQuestionPayload(draft),
          params: { control_space_id: knowledgeSpaceId },
        })
        toast.success(t(($) => $['qualityPage.createdToast'], { ns: 'knowledgeQuality' }))
      }
      onClose()
    } catch (mutationError) {
      setError(getErrorMessage(mutationError) ?? t(($) => $.unknownError, { ns: 'dataset' }))
    }

    setSubmitting(false)
    onPendingChange(false)
  }

  return (
    <GoldenQuestionDialogContent
      evidenceOptions={evidenceOptions}
      error={error}
      initialValue={session.value}
      knowledgeSpaceId={knowledgeSpaceId}
      mode={session.mode}
      pending={submitting || createMutation.isPending || updateMutation.isPending}
      onSubmit={submit}
    />
  )
}

function DeleteGoldenQuestionsContent({
  initialIds,
  knowledgeSpaceId,
  onClose,
  onDeletedIds,
  onPendingChange,
}: {
  initialIds: Set<string>
  knowledgeSpaceId: string
  onClose: () => void
  onDeletedIds: (deletedIds: Set<string>) => void
  onPendingChange: (pending: boolean) => void
}) {
  const { t } = useTranslation(['dataset', 'knowledgeQuality'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const [remainingIds, setRemainingIds] = useState(initialIds)
  const [submitting, setSubmitting] = useState(false)
  const deleteMutation = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.byQuestionId.delete.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )

  const deleteGolden = async () => {
    setSubmitting(true)
    onPendingChange(true)
    return await runWithCleanup(
      async () => {
        try {
          const ids = remainingIds
          const results = await Promise.allSettled(
            [...ids].map((questionId) =>
              deleteMutation
                .mutateAsync({
                  params: { control_space_id: knowledgeSpaceId, question_id: questionId },
                })
                .then(() => questionId),
            ),
          )
          const deletedIds = new Set(
            results.flatMap((result) => (result.status === 'fulfilled' ? [result.value] : [])),
          )
          const failedIds = new Set([...ids].filter((id) => !deletedIds.has(id)))
          onDeletedIds(deletedIds)
          if (failedIds.size > 0) {
            // A rejected delete may still have reached the server; the delete policy already invalidates onSettled.
            setRemainingIds(failedIds)
            const rejection = results.find((result) => result.status === 'rejected')
            toast.error(
              describeRequestError(
                rejection?.reason,
                t(($) => $.unknownError, { ns: 'dataset' }),
              ),
            )
            return
          }
          toast.success(
            t(($) => $['qualityPage.deletedToast'], { ns: 'knowledgeQuality', count: ids.size }),
          )
          onClose()
        } catch (error) {
          toast.error(getErrorMessage(error) ?? t(($) => $.unknownError, { ns: 'dataset' }))
        }
      },
      () => {
        setSubmitting(false)
        onPendingChange(false)
      },
    )
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>{tCommon(($) => $['operation.deleteConfirmTitle'])}</AlertDialogTitle>
        <AlertDialogDescription>
          {tCommon(($) => $['operation.confirmAction'])}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancelButton variant="secondary" disabled={submitting}>
          {tCommon(($) => $['operation.cancel'])}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          tone="destructive"
          loading={submitting}
          onClick={() => void deleteGolden()}
        >
          {tCommon(($) => $['operation.delete'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

export function GoldenQuestionsPanel({ actionSlot }: GoldenQuestionsPanelProps) {
  const { i18n, t } = useTranslation(['knowledgeSpace', 'dataset', 'knowledgeQuality'])
  const { space } = useKnowledgeSpace()
  const canEdit = useKnowledgeSpacePermission('knowledge_space_edit')
  const knowledgeSpaceId = space.control_space_id
  const [selection, setSelection] = useState<string[]>([])
  const [editorDialog] = useState(() => createDialogHandle<GoldenQuestionDialogState>())
  const [importDialog] = useState(() => createDialogHandle())
  const [deleteDialog] = useState(() => createAlertDialogHandle<Set<string>>())
  const editorPendingRef = useRef(false)
  const deletePendingRef = useRef(false)
  const importing =
    useIsMutating({
      mutationKey:
        consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.bulkImport.post.mutationKey(),
    }) > 0
  const queryOptions =
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.get.infiniteOptions({
      input: (pageParam) => ({
        params: { control_space_id: knowledgeSpaceId },
        query: {
          limit: qualityPageSize,
          ...(typeof pageParam === 'string' ? { cursor: pageParam } : {}),
        },
      }),
      getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
      initialPageParam: null as string | null,
    })
  const query = useInfiniteQuery(queryOptions)
  const items = query.data?.pages.flatMap((page) => page.data) ?? []
  const itemIds = items.map((item) => item.id)
  const itemIdSet = new Set(itemIds)
  const selected = selection.filter((id) => itemIdSet.has(id))

  const openCreate = () => {
    editorDialog.openWithPayload({
      mode: 'create',
      value: emptyGoldenQuestionDraft,
    })
  }
  const openEdit = (item: KnowledgeFsGoldenQuestionResponse) => {
    editorDialog.openWithPayload({
      id: item.id,
      mode: 'edit',
      value: {
        annotation: item.annotation,
        expectedEvidenceIds: item.expected_evidence_ids ?? [],
        matchPolicy: item.match_policy ?? 'all',
        question: item.question,
        tags: item.tags,
      },
    })
  }

  return (
    <>
      {actionSlot &&
        canEdit &&
        items.length > 0 &&
        createPortal(
          <>
            <Button className="gap-1" onClick={() => importDialog.open(null)}>
              <span aria-hidden className="i-ri-download-line size-4" />
              {t(($) => $['qualityPage.importCsv'], { ns: 'knowledgeQuality' })}
            </Button>
            <Button variant="primary" className="gap-1" onClick={openCreate}>
              <span aria-hidden className="i-ri-add-line size-4" />
              {t(($) => $['qualityPage.addGolden'], { ns: 'knowledgeQuality' })}
            </Button>
          </>,
          actionSlot,
        )}

      {query.isLoading ? (
        <div className="flex min-h-105 items-center justify-center">
          <LoadingPlaceholder />
        </div>
      ) : query.isError ? (
        <div className="flex min-h-105 flex-col items-center justify-center gap-3 text-center">
          <span aria-hidden className="i-ri-error-warning-line size-8 text-text-warning" />
          <p role="alert" className="system-sm-medium text-text-primary">
            {t(($) => $.unknownError, { ns: 'dataset' })}
          </p>
          <Button onClick={() => void query.refetch()}>
            {t(($) => $.retry, { ns: 'dataset' })}
          </Button>
        </div>
      ) : items.length ? (
        <CheckboxGroup
          className="mt-2.5 w-full overflow-x-auto pt-3"
          value={selected}
          onValueChange={setSelection}
          allValues={itemIds}
          disabled={!canEdit}
        >
          <table
            aria-label={t(($) => $['qualityPage.goldenTab'], { ns: 'knowledgeQuality' })}
            className="w-full min-w-195 table-fixed border-collapse"
          >
            <colgroup>
              <col className="w-7" />
              <col className="w-[30%]" />
              <col className="w-25.5" />
              <col />
              <col className="w-[22%]" />
              <col className="w-[13%]" />
              <col className="w-8" />
            </colgroup>
            <thead>
              <tr className="h-9 text-[11px] leading-4 font-medium text-text-tertiary">
                <td className="pe-3 align-middle">
                  <Checkbox
                    aria-label={t(($) => $['qualityPage.selectAll'], { ns: 'knowledgeQuality' })}
                    parent
                  />
                </td>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.question'], { ns: 'knowledgeSpace' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.statusLabel'], { ns: 'knowledgeQuality' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.tags'], { ns: 'knowledgeQuality' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.annotation'], { ns: 'knowledgeQuality' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.updated'], { ns: 'knowledgeQuality' })}
                </th>
                <td />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className="h-12 border-t border-divider-subtle">
                  <td className="pe-3 align-middle">
                    <Checkbox
                      aria-label={t(($) => $['qualityPage.selectQuestion'], {
                        ns: 'knowledgeQuality',
                        question: item.question,
                      })}
                      value={item.id}
                    />
                  </td>
                  <th scope="row" className="truncate pe-3 system-sm-medium text-text-primary">
                    {item.question ?? ''}
                  </th>
                  <td className="pe-3">
                    <GoldenStatus
                      reason={item.status_reason}
                      status={
                        item.status ??
                        ((item.expected_evidence_ids?.length ?? 0) > 0 ? 'active' : 'draft')
                      }
                    />
                  </td>
                  <td className="pe-3">
                    <div className="flex min-w-0 gap-1 overflow-hidden">
                      {visibleQualityTags(item.tags).map((tag) => (
                        <Badge key={tag} size="xs" className="max-w-full min-w-0 shrink">
                          <span title={tag} className="min-w-0 truncate">
                            {tag}
                          </span>
                        </Badge>
                      ))}
                    </div>
                  </td>
                  <td className="pe-3">
                    <GoldenAnnotation annotation={item.annotation} />
                  </td>
                  <td className="pe-3 system-xs-regular text-text-secondary">
                    {formatQualityUpdatedAt(item.updated_at, i18n.language)}
                  </td>
                  <td>
                    {canEdit && (
                      <Menu modal={false}>
                        <QualityRowMenuTrigger
                          label={t(($) => $['qualityPage.questionActions'], {
                            ns: 'knowledgeQuality',
                            question: item.question,
                          })}
                        />
                        <MenuContent align="end" className="w-50">
                          <MenuItem className="gap-2 px-3" onClick={() => openEdit(item)}>
                            <span aria-hidden className="i-ri-edit-line size-4" />
                            {t(($) => $['qualityPage.edit'], { ns: 'knowledgeQuality' })}
                          </MenuItem>
                          <MenuSeparator />
                          <MenuItem
                            variant="destructive"
                            className="gap-2 px-3"
                            onClick={() => deleteDialog.openWithPayload(new Set([item.id]))}
                          >
                            <span aria-hidden className="i-ri-delete-bin-line size-4" />
                            {t(($) => $['qualityPage.delete'], { ns: 'knowledgeQuality' })}
                          </MenuItem>
                        </MenuContent>
                      </Menu>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {query.hasNextPage && (
            <div className="flex min-w-195 justify-center border-t border-divider-subtle py-4">
              <Button loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
                {t(($) => $.loadMore)}
              </Button>
            </div>
          )}
        </CheckboxGroup>
      ) : (
        <div className="mt-2.5 flex h-140 flex-col items-center justify-center text-center">
          <span aria-hidden className="i-ri-thumb-up-line size-7 text-text-tertiary" />
          <h2 className="mt-3 system-md-semibold text-text-primary">
            {t(($) => $['qualityPage.goldenEmptyTitle'], { ns: 'knowledgeQuality' })}
          </h2>
          <p className="mt-1 max-w-lg system-xs-regular text-text-tertiary">
            {t(($) => $['qualityPage.goldenEmptyDescription'], { ns: 'knowledgeQuality' })}
          </p>
          {canEdit && (
            <div className="mt-4 flex gap-2">
              <Button className="gap-1" onClick={() => importDialog.open(null)}>
                <span aria-hidden className="i-ri-download-line size-4" />
                {t(($) => $['qualityPage.importCsv'], { ns: 'knowledgeQuality' })}
              </Button>
              <Button variant="primary" className="gap-1" onClick={openCreate}>
                <span aria-hidden className="i-ri-add-line size-4" />
                {t(($) => $['qualityPage.addGolden'], { ns: 'knowledgeQuality' })}
              </Button>
            </div>
          )}
        </div>
      )}

      {canEdit && selected.length > 0 && (
        <div className="fixed inset-s-[calc(50%+var(--new-rag-sidebar-width)/2)] bottom-6 flex h-12 -translate-x-1/2 items-center gap-2 rounded-xl border border-components-panel-border bg-components-panel-bg px-3 shadow-xl rtl:translate-x-1/2">
          <span className="system-sm-medium text-text-primary">
            {t(($) => $['qualityPage.selectedCount'], {
              ns: 'knowledgeQuality',
              count: selected.length,
            })}
          </span>
          <span aria-hidden className="h-5 w-px bg-divider-regular" />
          <Button
            variant="secondary"
            tone="destructive"
            onClick={() => deleteDialog.openWithPayload(new Set(selected))}
          >
            {t(($) => $['qualityPage.deleteEllipsis'], { ns: 'knowledgeQuality' })}
          </Button>
          <button
            type="button"
            aria-label={t(($) => $['qualityPage.clearSelection'], { ns: 'knowledgeQuality' })}
            className="flex size-7 items-center justify-center rounded-md text-text-tertiary outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => setSelection([])}
          >
            <span aria-hidden className="i-ri-close-line size-4" />
          </button>
        </div>
      )}

      <Dialog
        handle={editorDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && editorPendingRef.current)
            details.cancel()
        }}
      >
        {({ payload }) => (
          <DialogContent className="w-140">
            {payload && (
              <GoldenQuestionEditorContent
                session={payload}
                onClose={() => editorDialog.close()}
                onPendingChange={(pending) => {
                  editorPendingRef.current = pending
                }}
              />
            )}
          </DialogContent>
        )}
      </Dialog>
      <Dialog
        handle={importDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && importing) details.cancel()
        }}
      >
        <GoldenQuestionImportDialogContent />
      </Dialog>
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && deletePendingRef.current)
            details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent>
            {payload && (
              <DeleteGoldenQuestionsContent
                initialIds={payload}
                knowledgeSpaceId={knowledgeSpaceId}
                onClose={() => deleteDialog.close()}
                onDeletedIds={(deletedIds) =>
                  setSelection((current) => current.filter((id) => !deletedIds.has(id)))
                }
                onPendingChange={(pending) => {
                  deletePendingRef.current = pending
                }}
              />
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}
