import type { WorkflowEnvironmentVariableResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { Shape as HooksStoreShape } from '@/app/components/workflow/hooks-store/store'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { knowledgePipelineIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { toast } from '@/app/notifications'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { downloadBlob } from '@/utils/download'
import { runWithCleanup } from '@/utils/run-with-cleanup'

type DoSyncWorkflowDraft = HooksStoreShape['doSyncWorkflowDraft']

type PipelineDslDraftExportResult =
  | { status: 'exported' }
  | { status: 'confirmation-required'; secretEnvList: WorkflowEnvironmentVariableResponse[] }
  | { status: 'cancelled' }
  | { status: 'failed' }

export function usePipelineDslExport(doSyncWorkflowDraft: DoSyncWorkflowDraft) {
  const { t } = useTranslation(['app'])
  const describeRequestError = useRequestErrorDescriber()
  const { pipelineId } = useAtomValue(knowledgePipelineIdentityAtom)
  const workflowStore = useWorkflowStore()
  const isMountedRef = useRef(true)
  const isExportingRef = useRef(false)
  const isCheckingRef = useRef(false)

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const exportDSL = useCallback(
    async (include = false): Promise<boolean> => {
      if (!pipelineId || isExportingRef.current || isCheckingRef.current) return false

      isExportingRef.current = true
      return await runWithCleanup(
        async () => {
          try {
            const { knowledgeName } = workflowStore.getState()
            let syncFailed = false
            let syncError: unknown
            await doSyncWorkflowDraft(undefined, {
              onError: (error) => {
                syncFailed = true
                syncError = error
              },
            })
            if (syncFailed) {
              toast.error(
                describeRequestError(
                  syncError,
                  t(($) => $.exportFailed, { ns: 'app' }),
                ),
              )
              return false
            }

            const { data } = await consoleClient.rag.pipelines.byPipelineId.exports.get({
              params: { pipeline_id: pipelineId },
              query: { include_secret: String(include) },
            })
            const file = new Blob([data], { type: 'application/yaml' })
            downloadBlob({ data: file, fileName: `${knowledgeName}.pipeline` })
            return true
          } catch (error) {
            toast.error(
              describeRequestError(
                error,
                t(($) => $.exportFailed, { ns: 'app' }),
              ),
            )
            return false
          }
        },
        () => {
          isExportingRef.current = false
        },
      )
    },
    [describeRequestError, doSyncWorkflowDraft, pipelineId, t, workflowStore],
  )

  const exportDraft = useCallback(async (): Promise<PipelineDslDraftExportResult> => {
    if (!pipelineId || isExportingRef.current || isCheckingRef.current) return { status: 'failed' }

    isCheckingRef.current = true
    const earlyResult = await runWithCleanup(
      async (): Promise<PipelineDslDraftExportResult | undefined> => {
        try {
          const workflowDraft = await consoleClient.rag.pipelines.byPipelineId.workflows.draft.get({
            params: { pipeline_id: pipelineId },
          })
          if (!isMountedRef.current) return { status: 'cancelled' }
          const secretEnvList = workflowDraft.environment_variables.filter(
            (env) => env.value_type === 'secret',
          )
          if (secretEnvList.length > 0) return { status: 'confirmation-required', secretEnvList }
        } catch (error) {
          if (!isMountedRef.current) return { status: 'cancelled' }
          toast.error(
            describeRequestError(
              error,
              t(($) => $.exportFailed, { ns: 'app' }),
            ),
          )
          return { status: 'failed' }
        }
        return undefined
      },
      () => {
        isCheckingRef.current = false
      },
    )
    if (earlyResult) return earlyResult

    return (await exportDSL()) ? { status: 'exported' } : { status: 'failed' }
  }, [describeRequestError, exportDSL, pipelineId, t])

  return {
    exportDraft,
    exportDSL,
  }
}
