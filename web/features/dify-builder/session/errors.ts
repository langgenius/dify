import type {
  DifyBuilderErrorEventData,
  PostDifyBuilderSessionsErrors,
} from '@dify/contracts/api/console/dify-builder/types.gen'

export const UNEXPECTED_EOF_ERROR = 'Builder stream ended before a terminal event.'

export const requestErrorStatus = (error: unknown): number | undefined => {
  if (typeof error !== 'object' || error === null) return undefined
  if ('status' in error && typeof error.status === 'number') return error.status
  if ('data' in error) {
    const data = error.data
    if (typeof data === 'object' && data !== null && 'status' in data)
      return typeof data.status === 'number' ? data.status : undefined
  }
}

export type BuilderModelError = {
  code: Extract<PostDifyBuilderSessionsErrors[400], { code: `builder_model_${string}` }>['code']
  recoverable?: boolean | null
  retryPrompt?: string
}

export type SessionError = string | BuilderModelError

const modelError = (code: unknown, recoverable?: boolean | null): BuilderModelError | null => {
  switch (code) {
    case 'builder_model_invocation_failed':
    case 'builder_model_availability_unknown':
      return { code, recoverable }
    case 'builder_model_not_allowed':
    case 'builder_model_unavailable':
      return { code }
    default:
      return null
  }
}

const requestErrorBody = async (error: unknown): Promise<unknown> => {
  if (error instanceof Response) {
    try {
      return await error.clone().json()
    } catch {
      return undefined
    }
  }
  if (typeof error === 'object' && error !== null && 'data' in error) {
    const data = error.data
    return typeof data === 'object' && data !== null && 'body' in data ? data.body : data
  }
  return error
}

const formatRequestError = (error: unknown, body: unknown, fallback?: string): string => {
  const status = requestErrorStatus(error)
  if (error instanceof Response && body === undefined)
    return `HTTP ${error.status}${error.statusText ? `: ${error.statusText}` : ''}`
  if (typeof body === 'object' && body !== null) {
    const details = [
      'code' in body ? body.code : undefined,
      'message' in body ? body.message : undefined,
      'error' in body ? body.error : undefined,
    ].filter((value): value is string => typeof value === 'string' && value.length > 0)
    const message = [...new Set(details)].join(': ')
    if (message) return status ? `HTTP ${status}: ${message}` : message
  }
  if (status) return `HTTP ${status}`
  if (error instanceof Error) return error.message
  if (typeof error === 'string') return error
  return fallback ?? String(error)
}

export const requestErrorMessage = async (error: unknown, fallback?: string) =>
  formatRequestError(error, await requestErrorBody(error), fallback)

export const sessionRequestError = async (error: unknown): Promise<SessionError> => {
  const body = await requestErrorBody(error)
  if (typeof body === 'object' && body !== null && 'code' in body) {
    const failure = modelError(body.code)
    if (failure) return failure
  }
  return formatRequestError(error, body)
}

export const streamErrorMessage = (data: DifyBuilderErrorEventData) => {
  if (data.message) return data.message
  if (typeof data.code === 'string') return data.code
  return 'Builder command failed.'
}

export const sessionStreamError = (data: DifyBuilderErrorEventData): SessionError =>
  modelError(data.code, data.recoverable) ?? streamErrorMessage(data)
