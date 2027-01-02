import type { ClientContext } from '@orpc/client'
import type { StandardLinkInterceptorOptions } from '@orpc/client/standard'
import type { AnyContractRouter, ErrorMap } from '@orpc/contract'
import { ORPCError } from '@orpc/client'
import { getContractRouter, isContractProcedure, validateORPCError } from '@orpc/contract'

/** The errors documented for a route such as `GET /apps`. */
export async function loadConsoleErrorMap(route: string): Promise<ErrorMap | undefined> {
  const errors: Partial<Record<string, ErrorMap>> =
    await import('@dify/contracts/api/console/errors.gen')
  return errors[route]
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
  /** The contract, or a loader for the errors of one of its procedures. */
  source: AnyContractRouter | ((path: readonly string[]) => Promise<ErrorMap | undefined>),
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
          ? await source(path).catch(() => undefined)
          : contractErrorMap(source, path)
      if (!errorMap) throw error
      throw await validateORPCError(errorMap, error)
    }
  }
}
