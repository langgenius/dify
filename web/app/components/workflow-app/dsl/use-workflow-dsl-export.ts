import type { EnvironmentVariableItemResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { Shape as HooksStoreShape } from '@/app/components/workflow/hooks-store/store'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { exportAppDslFile } from '@/app/components/app/use-export-app-dsl'
import { workflowAppIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'

type DoSyncWorkflowDraft = HooksStoreShape['doSyncWorkflowDraft']

type WorkflowDslDraftExportResult =
  | { status: 'exported' }
  | { status: 'confirmation-required'; secretEnvList: EnvironmentVariableItemResponse[] }
  | { status: 'cancelled' }
  | { status: 'failed' }

export function useWorkflowDslExport(doSyncWorkflowDraft: DoSyncWorkflowDraft) {
  const { t } = useTranslation(['app'])
  const describeRequestError = useRequestErrorDescriber()
  const queryClient = useQueryClient()
  const isMountedRef = useRef(true)
  const isExportingRef = useRef(false)
  const isCheckingRef = useRef(false)

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const { appId } = useAtomValue(workflowAppIdentityAtom)
  const { data: appDetail } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
    }),
  )

  const exportDSL = useCallback(
    async (include = false): Promise<boolean> => {
      if (!appDetail || isExportingRef.current || isCheckingRef.current) return false

      isExportingRef.current = true
      return await runWithCleanup(
        async () => {
          try {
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

            await exportAppDslFile(queryClient, {
              appId: appDetail.id,
              appName: appDetail.name,
              includeSecret: include,
            })
            return true
          } catch (error) {
            toast.error(
              t(($) => $.exportFailed, { ns: 'app' }),
              { description: getErrorMessage(error) },
            )
            return false
          }
        },
        () => {
          isExportingRef.current = false
        },
      )
    },
    [appDetail, describeRequestError, doSyncWorkflowDraft, queryClient, t],
  )

  const exportDraft = useCallback(async (): Promise<WorkflowDslDraftExportResult> => {
    if (!appDetail || isExportingRef.current || isCheckingRef.current) return { status: 'failed' }

    isCheckingRef.current = true
    const earlyResult = await runWithCleanup(
      async (): Promise<WorkflowDslDraftExportResult | undefined> => {
        try {
          const { items } = await queryClient.query(
            consoleQuery.apps.byAppId.workflows.draft.environmentVariables.get.queryOptions({
              input: { params: { app_id: appDetail.id } },
              meta: { errorToast: false },
            }),
          )
          if (!isMountedRef.current) return { status: 'cancelled' }
          const secretEnvList = items.filter((env) => env.value_type === 'secret')
          if (secretEnvList.length > 0) return { status: 'confirmation-required', secretEnvList }
        } catch (error) {
          if (!isMountedRef.current) return { status: 'cancelled' }
          toast.error(
            t(($) => $.exportFailed, { ns: 'app' }),
            { description: getErrorMessage(error) },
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
  }, [appDetail, exportDSL, queryClient, t])

  return {
    exportDraft,
    exportDSL,
  }
}
