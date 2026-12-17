import type { MutationFunctionContext, QueryClient } from '@tanstack/react-query'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { invalidateQueryKeys } from '@/service/query-invalidation'

const TEXT_GENERATION_MODEL_TYPE = 'llm'

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null

const readErrorCodeFromPayload = (payload: unknown): string | null => {
  if (!isRecord(payload)) return null
  if (typeof payload.code === 'string' && payload.code) return payload.code
  if (isRecord(payload.body) && typeof payload.body.code === 'string' && payload.body.code)
    return payload.body.code
  return null
}

const affectsModelAvailability = (payload: unknown) => {
  const code = readErrorCodeFromPayload(payload)
  return (
    code === 'builder_model_unavailable' ||
    code === 'builder_model_not_allowed' ||
    code === 'builder_model_availability_unknown'
  )
}

const shouldRefreshModels = async (error: unknown): Promise<boolean> => {
  if (error instanceof Response) {
    try {
      const payload = (await error.clone().json()) as unknown
      return affectsModelAvailability(payload)
    } catch {
      return false
    }
  }
  return (
    isRecord(error) && (affectsModelAvailability(error) || affectsModelAvailability(error.data))
  )
}

export async function invalidateBuilderModelsOnError(
  consoleQuery: ConsoleQuery,
  client: QueryClient,
  error: unknown,
) {
  if (!(await shouldRefreshModels(error))) return
  await invalidateQueryKeys(client, [
    consoleQuery.workspaces.current.defaultModel.get.queryKey({
      input: { query: { model_type: TEXT_GENERATION_MODEL_TYPE } },
    }),
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
      input: { params: { model_type: TEXT_GENERATION_MODEL_TYPE } },
    }),
  ])
}

const builderReadPolicy = {
  queryOptions: {
    staleTime: 0,
    meta: { errorToast: false, invalidateAfterWrites: false },
  },
} as const

const builderWritePolicy = {
  mutationOptions: {
    meta: { invalidate: false, errorToast: false },
  },
} as const

export function difyBuilderPolicies(consoleQuery: ConsoleQuery): ConsolePolicies['difyBuilder'] {
  const modelAwareWritePolicy = {
    mutationOptions: {
      meta: { invalidate: false, errorToast: false } as const,
      onError: (
        error: unknown,
        _variables: unknown,
        _onMutateResult: unknown,
        { client }: MutationFunctionContext,
      ) => invalidateBuilderModelsOnError(consoleQuery, client, error),
    },
  }

  return {
    sessions: {
      post: modelAwareWritePolicy,
      bySessionId: {
        get: builderReadPolicy,
        conversation: {
          get: {
            queryOptions: builderReadPolicy.queryOptions,
            infiniteOptions: builderReadPolicy.queryOptions,
          },
        },
        fixIntents: {
          get: builderReadPolicy,
          post: modelAwareWritePolicy,
        },
        actions: { post: modelAwareWritePolicy },
        messages: { post: modelAwareWritePolicy },
        clear: { post: builderWritePolicy },
        abandon: { post: builderWritePolicy },
        stop: { post: builderWritePolicy },
        resume: { post: builderWritePolicy },
      },
    },
  }
}
