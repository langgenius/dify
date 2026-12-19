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

const isModelUnavailableError = async (error: unknown): Promise<boolean> => {
  if (error instanceof Response) {
    try {
      const payload = (await error.clone().json()) as unknown
      return readErrorCodeFromPayload(payload) === 'model_unavailable'
    } catch {
      return false
    }
  }
  if (!isRecord(error)) return false
  if (readErrorCodeFromPayload(error) === 'model_unavailable') return true
  if (isRecord(error.data) && readErrorCodeFromPayload(error.data) === 'model_unavailable')
    return true
  return false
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
      onError: async (
        error: unknown,
        _variables: unknown,
        _onMutateResult: unknown,
        context: { client: Parameters<typeof invalidateQueryKeys>[0] },
      ) => {
        if (!(await isModelUnavailableError(error))) return
        await invalidateQueryKeys(context.client, [
          consoleQuery.workspaces.current.defaultModel.get.queryKey({
            input: { query: { model_type: TEXT_GENERATION_MODEL_TYPE } },
          }),
          consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
            input: { params: { model_type: TEXT_GENERATION_MODEL_TYPE } },
          }),
        ])
      },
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
