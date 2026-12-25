import type { GoldenQuestionDraft, GoldenQuestionEvidenceOption } from '../quality/types'
import type { RetrievalEvidence } from './model'
import type { BadCaseReason, QualityDecision } from './results'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValueRawSync } from 'jotai'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { throwError } from '@/utils/throw-error'
import { GoldenQuestionDialogContent } from '../quality/golden-question-dialog'
import { newKnowledgeQualityBadCasesPath, newKnowledgeQualityPath } from '../routes'
import { useKnowledgeSpacePermission } from '../space/context'
import { QualityActions } from './results'
import { retrievalResultFactsAtom, retrievalRuntimeQueryFactsAtom } from './state/graph'
import { retrievalKnowledgeSpaceIdAtom } from './state/inputs'

type GoldenQuestionPromotion = {
  evidenceOptions: GoldenQuestionEvidenceOption[]
  resultKey: string
  value: GoldenQuestionDraft
}

function goldenQuestionEvidenceOptions(
  evidence: readonly RetrievalEvidence[],
): GoldenQuestionEvidenceOption[] {
  const options = new Map<string, GoldenQuestionEvidenceOption>()
  for (const item of evidence) {
    if (!item.chunkId) continue
    const sectionPath = item.documentName
      ? item.title === item.documentName
        ? [item.documentName]
        : [item.documentName, item.title]
      : [item.title]
    options.set(item.chunkId, {
      node_id: item.chunkId,
      ...(item.score === undefined ? {} : { score: item.score }),
      section_path: sectionPath,
      text: item.text,
    })
  }
  return [...options.values()]
}

function GoldenPromotionDialogBody({
  knowledgeSpaceId,
  onClose,
  onPendingChange,
  onPromoted,
  promotion,
}: {
  knowledgeSpaceId: string
  onClose: () => void
  onPendingChange: (pendingKey: string | undefined) => void
  onPromoted: (resultKey: string) => void
  promotion: GoldenQuestionPromotion
}) {
  const { t } = useTranslation(['dataset'])
  const describeRequestError = useRequestErrorDescriber()
  const [error, setError] = useState<{ error: unknown }>()
  const { isPending, mutateAsync: createGoldenQuestion } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.post.mutationOptions({
      // The promotion dialog shows the failure next to its submit button.
      meta: { errorToast: false },
    }),
  )

  const submitGoldenPromotion = async (draft: GoldenQuestionDraft) => {
    setError(undefined)
    onPendingChange(promotion.resultKey)
    try {
      await createGoldenQuestion({
        body: {
          annotation: draft.annotation,
          expected_evidence_ids: draft.expectedEvidenceIds,
          match_policy: draft.matchPolicy,
          question: draft.question,
          tags: draft.tags,
        },
        params: { control_space_id: knowledgeSpaceId },
      })
      onPromoted(promotion.resultKey)
      onClose()
    } catch (mutationError) {
      setError({ error: mutationError })
    }

    onPendingChange(undefined)
  }

  return (
    <GoldenQuestionDialogContent
      evidenceOptions={promotion.evidenceOptions}
      error={
        error &&
        describeRequestError(
          error.error,
          t(($) => $.unknownError, { ns: 'dataset' }),
        )
      }
      initialValue={promotion.value}
      knowledgeSpaceId={knowledgeSpaceId}
      mode="promote"
      pending={isPending}
      onSubmit={submitGoldenPromotion}
    />
  )
}

export function RetrievalQualityWorkflow() {
  const { t } = useTranslation(['dataset'])
  const queryClient = useQueryClient()
  const { mutateAsync: createBadCase } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const canEditQuality = useKnowledgeSpacePermission('knowledge_space_edit')
  const knowledgeSpaceId = useAtomValueRawSync(retrievalKnowledgeSpaceIdAtom)
  const {
    currentEvidence,
    resultKey,
    selectedDataError,
    selectedFailed,
    selectedIsLoading,
    selectedOpenBadCaseId,
    selectedQuery,
    selectedResearchActive,
    selectedTraceId,
  } = useAtomValueRawSync(retrievalResultFactsAtom)
  const { refetchTraces } = useAtomValueRawSync(retrievalRuntimeQueryFactsAtom)
  const [qualityDecisions, setQualityDecisions] = useState<Record<string, QualityDecision>>({})
  const [qualityPendingKey, setQualityPendingKey] = useState<string>()
  const [promotionDialog] = useState(() => createDialogHandle<GoldenQuestionPromotion>())
  const promotionPendingRef = useRef(false)

  const startGoldenPromotion = () => {
    if (!canEditQuality || !resultKey || !selectedQuery) return
    promotionDialog.openWithPayload({
      evidenceOptions: goldenQuestionEvidenceOptions(currentEvidence),
      resultKey,
      value: {
        annotation: '',
        expectedEvidenceIds: [],
        matchPolicy: 'all',
        question: selectedQuery,
        tags: ['retrieval-test'],
      },
    })
  }

  const saveBadCase = async (reason: BadCaseReason) => {
    // A bad case is keyed by its trace; image-only traces have no query text but are still valid.
    if (!resultKey || !selectedTraceId) return
    setQualityPendingKey(resultKey)
    try {
      try {
        await createBadCase({
          body: {
            reason,
            tags: ['retrieval-test'],
            trace_id: selectedTraceId,
          },
          params: { control_space_id: knowledgeSpaceId },
        })
      } catch (error) {
        // 409: the trace already has an unresolved bad case, so the record is in the wanted state.
        if (getHttpErrorStatus(error) !== 409) throwError(error)
        // A successful create leaves the list to the invalidation fallback; this one failed.
        void invalidateQueryKeys(queryClient, [
          consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.get.key({
            input: { params: { control_space_id: knowledgeSpaceId } },
            type: 'infinite',
          }),
        ])
      }
      setQualityDecisions((current) => ({ ...current, [resultKey]: 'bad-case' }))
      void refetchTraces()
    } catch (error) {
      toast.error(getErrorMessage(error) ?? t(($) => $.unknownError, { ns: 'dataset' }))
    }

    setQualityPendingKey(undefined)
  }

  const actionsVisible = Boolean(
    canEditQuality &&
    !selectedIsLoading &&
    !selectedFailed &&
    !selectedDataError &&
    !selectedResearchActive &&
    resultKey,
  )
  const qualityDecision = resultKey
    ? (qualityDecisions[resultKey] ?? (selectedOpenBadCaseId ? 'bad-case' : undefined))
    : undefined

  return (
    <>
      {actionsVisible && resultKey && (
        <QualityActions
          badCaseAvailable={Boolean(selectedTraceId)}
          noResults={currentEvidence.length === 0}
          decision={qualityDecision}
          onBadCase={saveBadCase}
          onGolden={startGoldenPromotion}
          pending={qualityPendingKey === resultKey}
          qualityHref={
            qualityDecision === 'bad-case'
              ? newKnowledgeQualityBadCasesPath(knowledgeSpaceId)
              : newKnowledgeQualityPath(knowledgeSpaceId)
          }
        />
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
              <GoldenPromotionDialogBody
                knowledgeSpaceId={knowledgeSpaceId}
                promotion={payload}
                onClose={() => promotionDialog.close()}
                onPendingChange={(pendingKey) => {
                  promotionPendingRef.current = Boolean(pendingKey)
                  setQualityPendingKey(pendingKey)
                }}
                onPromoted={(promotedResultKey) =>
                  setQualityDecisions((current) => ({ ...current, [promotedResultKey]: 'golden' }))
                }
              />
            )}
          </DialogContent>
        )}
      </Dialog>
    </>
  )
}
