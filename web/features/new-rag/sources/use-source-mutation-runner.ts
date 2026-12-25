import type { SourceAction } from './source-list-model'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { knowledgeFsRequestFailureMessageKey } from '../knowledge-fs-task-error'

export function useSourceMutationRunner() {
  const { t } = useTranslation(['knowledgeSpace'])
  const { t: tError } = useTranslation(['knowledgeErrors'])
  const queryClient = useQueryClient()
  const [pendingAction, setPendingAction] = useState<SourceAction>()

  const runAction = async <Result>(
    action: SourceAction,
    mutation: () => Promise<Result>,
    onAccepted?: (result: Result) => void,
    beforeAction?: () => Promise<boolean>,
  ) => {
    if (pendingAction) return false
    setPendingAction(action)
    return await runWithCleanup(
      async () => {
        if (beforeAction && !(await beforeAction())) return false
        let result: Result
        try {
          result = await mutation()
        } catch (error) {
          const messageKey = await knowledgeFsRequestFailureMessageKey(error)
          toast.error(
            messageKey
              ? tError(($) => $[messageKey])
              : (getErrorMessage(error) ?? t(($) => $.sourcesErrorDescription)),
          )
          try {
            await invalidateQueryKeys(queryClient, [
              consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.get.key(),
            ])
          } catch {
            return false
          }
          return false
        }
        onAccepted?.(result)

        try {
          await invalidateQueryKeys(
            queryClient,
            [consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.get.key()],
            { throwOnError: true },
          )
        } catch {
          // The accepted mutation is already reflected by the feature graph.
        }
        return true
      },
      () => {
        setPendingAction(undefined)
      },
    )
  }

  return { pendingAction, runAction }
}
