import type { ClientContext } from '@orpc/client'
import type { StandardLinkInterceptorOptions } from '@orpc/client/standard'
import type { AnyContractRouter, ErrorMap } from '@orpc/contract'
import type { OperationRoute } from './operation-routes'
import { errorLoaders } from '@dify/contracts/api/console/orpc.gen'
import { ORPCError } from '@orpc/client'
import { getContractRouter, isContractProcedure, validateORPCError } from '@orpc/contract'

/** The errors a compiled Console operation documents, without the rest of its contract. */
export async function loadConsoleErrorMap(
  segment: string,
  { method, path }: OperationRoute,
): Promise<ErrorMap | undefined> {
  const load = (errorLoaders as Partial<Record<string, (typeof errorLoaders)['apps']>>)[segment]
  return (await load?.())?.[`${method.toUpperCase()} ${path}`]
}

function contractErrorMap(contract: AnyContractRouter, path: readonly string[]) {
  const procedure = getContractRouter(contract, path)
  return isContractProcedure(procedure) ? procedure['~orpc'].errorMap : undefined
}

/**
 * Link interceptor that marks a backend error as a defined oRPC error when the procedure's
 * contract documents its `code` for that status (and its body matches), so callers can
 * narrow it with `isDefinedError`. Undocumented errors stay undefined.
 *
 * A defined error's `data` is the zod-parsed body, so keys outside the documented error body
 * (`code`, `message`, `status`, `params`, `details`) are dropped; read extra legacy keys from
 * an undefined error or document them on the backend error class.
 */
export function validateDefinedErrors<TContext extends ClientContext>(
  /** The contract, or a loader for the errors of the only procedure the link calls. */
  source: AnyContractRouter | (() => Promise<ErrorMap | undefined>),
) {
  return async ({
    next,
    path,
  }: StandardLinkInterceptorOptions<TContext> & {
    next: () => Promise<unknown>
  }): Promise<unknown> => {
    try {
      return await next()
    } catch (error) {
      if (!(error instanceof ORPCError)) throw error
      // Documented codes are snake_case. Upper-case ones are oRPC's names for a bare HTTP status,
      // which must not wait for documented errors to load.
      if (/^[A-Z_]+$/.test(String(error.code))) throw error
      // Errors that fail to load must not replace the original HTTP error.
      const errorMap =
        typeof source === 'function'
          ? await source().catch(() => undefined)
          : contractErrorMap(source, path)
      if (!errorMap) throw error
      throw await validateORPCError(errorMap, error)
    }
  }
}
