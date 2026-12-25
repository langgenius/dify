import type { KnowledgeFsBadCaseResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { GoldenQuestionDraft } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Menu, MenuContent, MenuItem, MenuSeparator } from '@langgenius/dify-ui/menu'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import { consoleClient, consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getErrorMessage } from '@/utils/error-message'
import { throwError } from '@/utils/throw-error'
import { newKnowledgeRetrievalTestPath } from '../routes'
import { useKnowledgeSpace, useKnowledgeSpacePermission } from '../space/context'
import { GoldenQuestionDialogContent } from './golden-question-dialog'
import {
  formatQualityUpdatedAt,
  goldenQuestionPayload,
  qualityPageSize,
  visibleQualityTags,
} from './quality-model'
import { QualityRowMenuTrigger } from './quality-row-menu-trigger'

// A rejected update may still have dismissed the case; the caller confirmed it did.
const refreshBadCases = (queryClient: QueryClient, knowledgeSpaceId: string) =>
  invalidateQueryKeys(queryClient, [
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.get.key({
      input: { params: { control_space_id: knowledgeSpaceId } },
      type: 'infinite',
    }),
  ])

function BadCaseReason({
  question,
  reason,
  tags,
}: {
  question?: string
  reason: string
  tags: string[]
}) {
  const { t } = useTranslation(['dataset', 'knowledgeQuality', 'knowledgeSpace'])
  const normalized = reason.toLowerCase()
  if (normalized === 'low-score' || (normalized.includes('low') && normalized.includes('score')))
    return t(($) => $['qualityPage.reasonValues.lowScore'], { ns: 'knowledgeSpace' })
  if (normalized.includes('outdated'))
    return t(($) => $['qualityPage.reasonValues.outdatedContent'], { ns: 'knowledgeQuality' })
  if (
    (tags.includes('retrieval-test') && reason.trim() === question?.trim()) ||
    normalized.includes('retrieval') ||
    normalized.includes('miss')
  )
    return t(($) => $['qualityPage.reasonValues.retrievalMiss'], { ns: 'knowledgeSpace' })
  if (normalized.includes('coverage') || normalized.includes('evidence'))
    return t(($) => $['qualityPage.reasonValues.coverageGap'], { ns: 'knowledgeQuality' })
  return reason
}

function BadCaseStatus({ status }: { status: KnowledgeFsBadCaseResponse['status'] }) {
  const { t } = useTranslation(['dataset', 'knowledgeQuality'])
  const visibleStatus = status === 'dismissed' ? 'fixed' : status
  return (
    <div className="flex h-5 items-center gap-1.5 system-xs-medium text-text-primary">
      <span
        aria-hidden
        className={cn(
          'size-1.5 rounded-sm border shadow-xs',
          visibleStatus === 'open' &&
            'border-util-colors-warning-warning-600 bg-util-colors-warning-warning-400 shadow-util-colors-warning-warning-200',
          visibleStatus === 'replaying' &&
            'border-util-colors-blue-light-blue-light-600 bg-util-colors-blue-light-blue-light-400 shadow-util-colors-blue-light-blue-light-200',
          visibleStatus === 'fixed' &&
            'border-util-colors-green-green-600 bg-util-colors-green-green-400 shadow-util-colors-green-green-200',
        )}
      />
      {t(($) => $[`qualityPage.status.${visibleStatus}`], { ns: 'knowledgeQuality' })}
    </div>
  )
}

type BadCasePromotionSession = {
  id: string
  value: GoldenQuestionDraft
}

function BadCasePromotionContent({
  onClose,
  onPendingChange,
  promotedGoldenQuestionIdsRef,
  session,
}: {
  onClose: () => void
  onPendingChange: (pending: boolean) => void
  promotedGoldenQuestionIdsRef: React.RefObject<Map<string, string>>
  session: BadCasePromotionSession
}) {
  const { t } = useTranslation(['dataset', 'knowledgeQuality'])
  const { space } = useKnowledgeSpace()
  const knowledgeSpaceId = space.control_space_id
  const queryClient = useQueryClient()
  const [error, setError] = useState<string>()
  const [submitting, setSubmitting] = useState(false)
  const createGoldenMutation = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deleteGoldenMutation = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.byQuestionId.delete.mutationOptions(
      {
        // Only rolls back a failed promotion; the dialog shows the original failure.
        meta: { errorToast: false },
      },
    ),
  )
  const { mutateAsync: updateBadCase } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.byBadCaseId.patch.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )

  const getBadCase = (badCaseId: string) =>
    consoleClient.knowledgeFs.spaces.byControlSpaceId.quality.badCases.byBadCaseId.get({
      params: { bad_case_id: badCaseId, control_space_id: knowledgeSpaceId },
    })
  const markBadCaseDismissed = async (
    badCase: KnowledgeFsBadCaseResponse,
    tags: string[] = badCase.tags,
  ) => {
    try {
      await updateBadCase({
        body: {
          expected_revision: badCase.revision,
          status: 'dismissed',
          tags,
        },
        params: { bad_case_id: badCase.id, control_space_id: knowledgeSpaceId },
      })
    } catch (mutationError) {
      const refreshed = await getBadCase(badCase.id).catch(() => undefined)
      if (refreshed?.status !== 'dismissed') throw mutationError
      // The policy refreshes the list after a successful update; this one failed.
      await refreshBadCases(queryClient, knowledgeSpaceId)
    }
  }

  const submit = async (draft: GoldenQuestionDraft) => {
    setError(undefined)
    setSubmitting(true)
    onPendingChange(true)
    try {
      const badCase = await getBadCase(session.id)
      let goldenQuestionId = promotedGoldenQuestionIdsRef.current.get(badCase.id)
      if (!goldenQuestionId) {
        const createdGoldenQuestion = await createGoldenMutation.mutateAsync({
          body: {
            ...goldenQuestionPayload(draft),
            source_bad_case_id: badCase.id,
          },
          params: { control_space_id: knowledgeSpaceId },
        })
        goldenQuestionId = createdGoldenQuestion.id
        promotedGoldenQuestionIdsRef.current.set(badCase.id, goldenQuestionId)
      }
      try {
        await markBadCaseDismissed(badCase, visibleQualityTags(badCase.tags))
        promotedGoldenQuestionIdsRef.current.delete(badCase.id)
      } catch (mutationError) {
        try {
          await deleteGoldenMutation.mutateAsync({
            params: { control_space_id: knowledgeSpaceId, question_id: goldenQuestionId },
          })
          promotedGoldenQuestionIdsRef.current.delete(badCase.id)
        } catch {
          // Keep the created ID so retrying resumes dismissal without creating a duplicate.
        }
        throw mutationError
      }
      toast.success(t(($) => $['qualityPage.promotedToast'], { ns: 'knowledgeQuality' }))
      onClose()
    } catch (mutationError) {
      setError(getErrorMessage(mutationError) ?? t(($) => $.unknownError, { ns: 'dataset' }))
    } finally {
      setSubmitting(false)
      onPendingChange(false)
    }
  }

  return (
    <GoldenQuestionDialogContent
      error={error}
      initialValue={session.value}
      knowledgeSpaceId={knowledgeSpaceId}
      mode="promote"
      pending={submitting || createGoldenMutation.isPending || deleteGoldenMutation.isPending}
      onSubmit={submit}
    />
  )
}

function BadCaseRow({
  item,
  onPromote,
}: {
  item: KnowledgeFsBadCaseResponse
  onPromote: (item: KnowledgeFsBadCaseResponse) => void
}) {
  const { i18n, t } = useTranslation(['dataset', 'knowledgeQuality'])
  const { space } = useKnowledgeSpace()
  const canEdit = useKnowledgeSpacePermission('knowledge_space_edit')
  const knowledgeSpaceId = space.control_space_id
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [pending, setPending] = useState(false)
  const { mutateAsync: updateBadCase } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.byBadCaseId.patch.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )

  const getBadCase = () =>
    consoleClient.knowledgeFs.spaces.byControlSpaceId.quality.badCases.byBadCaseId.get({
      params: { bad_case_id: item.id, control_space_id: knowledgeSpaceId },
    })
  const openTrace = async (retest: boolean) => {
    setPending(true)
    try {
      const reference =
        await consoleClient.knowledgeFs.spaces.byControlSpaceId.quality.badCases.byBadCaseId.traceReference.get(
          { params: { bad_case_id: item.id, control_space_id: knowledgeSpaceId } },
        )
      const search = new URLSearchParams(
        retest
          ? { retest: reference.trace_id, trace: reference.trace_id }
          : { trace: reference.trace_id },
      )
      void navigate(`${newKnowledgeRetrievalTestPath(knowledgeSpaceId)}?${search.toString()}`)
    } catch (error) {
      toast.error(getErrorMessage(error) ?? t(($) => $.unknownError, { ns: 'dataset' }))
      setPending(false)
    }
  }
  const ignore = async () => {
    setPending(true)
    try {
      const badCase = await getBadCase()
      try {
        await updateBadCase({
          body: {
            expected_revision: badCase.revision,
            status: 'dismissed',
            tags: badCase.tags,
          },
          params: { bad_case_id: badCase.id, control_space_id: knowledgeSpaceId },
        })
      } catch (mutationError) {
        const refreshed = await getBadCase().catch(() => undefined)
        if (refreshed?.status !== 'dismissed') throwError(mutationError)
        // The row leaves with the refetch; the policy refreshes after a successful update.
        await refreshBadCases(queryClient, knowledgeSpaceId)
      }
    } catch (error) {
      toast.error(getErrorMessage(error) ?? t(($) => $.unknownError, { ns: 'dataset' }))
      setPending(false)
    }
  }

  return (
    <tr className="h-12 border-t border-divider-subtle">
      <th scope="row" className="truncate pe-3 system-sm-medium text-text-primary">
        {item.question}
      </th>
      <td className="pe-3">
        <BadCaseStatus status={item.status} />
      </td>
      <td className="pe-3 system-xs-regular text-text-secondary">
        <BadCaseReason question={item.question} reason={item.reason} tags={item.tags} />
      </td>
      <td className="pe-3 system-xs-regular text-text-secondary">
        {formatQualityUpdatedAt(item.updated_at, i18n.language)}
      </td>
      <td>
        <Menu modal={false}>
          <QualityRowMenuTrigger
            disabled={pending}
            label={t(($) => $['qualityPage.questionActions'], {
              ns: 'knowledgeQuality',
              question: item.question ?? '',
            })}
          />
          <MenuContent align="end" className="w-50">
            {canEdit &&
              (item.status === 'fixed' ? (
                <MenuItem className="gap-2 px-3" onClick={() => onPromote(item)}>
                  <span aria-hidden className="i-ri-star-line size-4" />
                  {t(($) => $['qualityPage.toGolden'], { ns: 'knowledgeQuality' })}
                </MenuItem>
              ) : (
                <MenuItem
                  className="gap-2 px-3"
                  disabled={item.status === 'replaying' || pending}
                  onClick={() => void openTrace(true)}
                >
                  <span aria-hidden className="i-ri-restart-line size-4" />
                  {t(($) => $['qualityPage.replay'], { ns: 'knowledgeQuality' })}
                </MenuItem>
              ))}
            <MenuItem
              className="gap-2 px-3"
              disabled={pending}
              onClick={() => void openTrace(false)}
            >
              <span aria-hidden className="i-ri-arrow-right-up-line size-4" />
              {t(($) => $['qualityPage.openTrace'], { ns: 'knowledgeQuality' })}
            </MenuItem>
            {canEdit && item.status !== 'fixed' && (
              <MenuItem className="gap-2 px-3" disabled={pending} onClick={() => onPromote(item)}>
                <span aria-hidden className="i-ri-star-line size-4" />
                {t(($) => $['qualityPage.toGolden'], { ns: 'knowledgeQuality' })}
              </MenuItem>
            )}
            {canEdit && <MenuSeparator />}
            {canEdit && (
              <MenuItem className="gap-2 px-3" disabled={pending} onClick={() => void ignore()}>
                <span aria-hidden className="i-ri-eye-off-line size-4" />
                {t(($) => $['qualityPage.ignore'], { ns: 'knowledgeQuality' })}
              </MenuItem>
            )}
          </MenuContent>
        </Menu>
      </td>
    </tr>
  )
}

export function BadCasesPanel() {
  const { t } = useTranslation(['knowledgeSpace', 'dataset', 'knowledgeQuality'])
  const { space } = useKnowledgeSpace()
  const knowledgeSpaceId = space.control_space_id
  const [promotionDialog] = useState(() => createDialogHandle<BadCasePromotionSession>())
  const promotionPendingRef = useRef(false)
  const promotedGoldenQuestionIdsRef = useRef(new Map<string, string>())
  const badCaseQueryOptions =
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.get.infiniteOptions({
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
  const query = useInfiniteQuery(badCaseQueryOptions)
  const items = (query.data?.pages.flatMap((page) => page.data) ?? []).filter(
    (item) => item.status !== 'dismissed',
  )

  const openPromotion = (item: KnowledgeFsBadCaseResponse) =>
    promotionDialog.openWithPayload({
      id: item.id,
      value: {
        annotation: '',
        expectedEvidenceIds: [],
        matchPolicy: 'all',
        question: item.question ?? '',
        tags: visibleQualityTags(item.tags),
      },
    })

  return (
    <>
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
        <div className="mt-2.5 w-full overflow-x-auto pt-3">
          <table
            aria-label={t(($) => $['qualityPage.badCasesTab'], { ns: 'knowledgeQuality' })}
            className="w-full min-w-202 table-fixed border-collapse"
          >
            <colgroup>
              <col />
              <col className="w-38" />
              <col className="w-48" />
              <col className="w-33" />
              <col className="w-20" />
            </colgroup>
            <thead>
              <tr className="h-9 text-[11px] leading-4 font-medium text-text-tertiary">
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.question'], { ns: 'knowledgeSpace' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.statusLabel'], { ns: 'knowledgeQuality' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.reason'], { ns: 'knowledgeQuality' })}
                </th>
                <th scope="col" className="pe-3">
                  {t(($) => $['qualityPage.updated'], { ns: 'knowledgeQuality' })}
                </th>
                <td />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <BadCaseRow key={item.id} item={item} onPromote={openPromotion} />
              ))}
            </tbody>
          </table>
          {query.hasNextPage && (
            <div className="flex min-w-202 justify-center border-t border-divider-subtle py-4">
              <Button loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
                {t(($) => $.loadMore)}
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div className="mt-2.5 flex h-140 flex-col items-center justify-center text-center">
          <span aria-hidden className="i-ri-check-line size-7 text-text-tertiary" />
          <h2 className="mt-3 system-md-semibold text-text-primary">
            {t(($) => $['qualityPage.badCasesEmptyTitle'], { ns: 'knowledgeQuality' })}
          </h2>
          <p className="mt-1 max-w-136 system-xs-regular text-text-tertiary">
            {t(($) => $['qualityPage.badCasesEmptyDescription'], { ns: 'knowledgeQuality' })}
          </p>
          {query.hasNextPage && (
            <Button
              className="mt-4"
              loading={query.isFetchingNextPage}
              onClick={() => void query.fetchNextPage()}
            >
              {t(($) => $.loadMore)}
            </Button>
          )}
        </div>
      )}

      <Dialog
        handle={promotionDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && promotionPendingRef.current)
            details.cancel()
        }}
      >
        {({ payload }) => (
          <DialogContent className="w-140">
            {payload && (
              <BadCasePromotionContent
                promotedGoldenQuestionIdsRef={promotedGoldenQuestionIdsRef}
                session={payload}
                onClose={() => promotionDialog.close()}
                onPendingChange={(pending) => {
                  promotionPendingRef.current = pending
                }}
              />
            )}
          </DialogContent>
        )}
      </Dialog>
    </>
  )
}
