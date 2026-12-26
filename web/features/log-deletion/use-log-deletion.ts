import type {
  LogDeletionCreatePayload,
  LogDeletionTaskResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { consoleClient } from '@/service/console'
import { ORPCError } from '@orpc/client'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { isUnansweredRequest } from '@/service/client-error'
import { consoleQuery } from '@/service/console'

const app = consoleQuery.apps.byAppId.logDeletions
const agent = consoleQuery.agent.byAgentId.logDeletions

export type DeletionTarget =
  | Parameters<typeof consoleClient.apps.byAppId.logDeletions.post>[0]['params']
  | Parameters<typeof consoleClient.agent.byAgentId.logDeletions.post>[0]['params']

// A preview ID is single-use. Never reuse it after leaving the selection or
// silently replace it while the owner is confirming the deletion.
const previewOptions = {
  meta: { errorToast: false },
  retry: false,
  staleTime: 'static',
  gcTime: 0,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
} as const

export type DeletionFormProps = {
  active: boolean
  onSubmitted: (task: LogDeletionTaskResponse) => void
  onConflict: () => void
}

export function useLogDeletion(
  params: DeletionTarget,
  filters: LogDeletionTaskResponse['filters'] | null,
  { onSubmitted, onConflict }: Omit<DeletionFormProps, 'active'>,
) {
  const createOptions = {
    meta: { errorToast: false },
    retry: false,
    networkMode: 'always',
    onSuccess: onSubmitted,
    onError(error: unknown) {
      // The server may have accepted a request whose response never reached the browser.
      if (
        isUnansweredRequest(error) ||
        (error instanceof ORPCError &&
          (error.code === 'log_deletion_task_in_progress' || error.status >= 500))
      )
        onConflict()
    },
  } as const
  const appCreate = useMutation(app.post.mutationOptions(createOptions))
  const agentCreate = useMutation(agent.post.mutationOptions(createOptions))
  const create = 'agent_id' in params ? agentCreate : appCreate

  const preview = useQuery(
    'agent_id' in params
      ? agent.preview.post.queryOptions({
          ...previewOptions,
          enabled: create.isIdle && filters !== null,
          input: filters?.log_kind === 'agent' ? { params, body: { filters } } : skipToken,
        })
      : app.preview.post.queryOptions({
          ...previewOptions,
          enabled: create.isIdle && filters !== null,
          input:
            filters && filters.log_kind !== 'agent' ? { params, body: { filters } } : skipToken,
        }),
  )
  function submit(body: LogDeletionCreatePayload) {
    if (!create.isIdle || preview.isFetching || body.preview_id !== preview.data?.preview_id) return
    if ('agent_id' in params) agentCreate.mutate({ params, body })
    else appCreate.mutate({ params, body })
  }

  return { preview, create, submit }
}
