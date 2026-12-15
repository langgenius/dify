import type { CommandContext } from '@/plugins/base'
import type { HttpRequest } from '@/plugins/http'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { http } from '@/plugins/http'
import { token } from '@/plugins/token'

// The cheapest call each kind of device-flow token may make, keyed by the token's prefix. The
// prefix is the server's own record of the token kind; login.yml's `account` can be missing in
// files written by older versions.
const PROBE_BY_TOKEN_PREFIX: Readonly<Record<string, HttpRequest>> = {
  dfoa_: { method: 'GET', path: '/openapi/v1/account' },
  dfoe_: {
    method: 'GET',
    path: '/openapi/v1/permitted-external-apps',
    query: { page: '1', limit: '1' },
  },
}

// A token this process cannot read serves no command here either, so it counts as gone.
const GONE_CODES: readonly string[] = [
  ErrorCode.AuthExpired,
  ErrorCode.NotLoggedIn,
  ErrorCode.KeyringUnavailable,
]

function isGone(err: unknown): boolean {
  return err instanceof BaseError && GONE_CODES.includes(err.code)
}

function probeFor(bearer: string): HttpRequest | undefined {
  const prefix = Object.keys(PROBE_BY_TOKEN_PREFIX).find((p) => bearer.startsWith(p))
  return prefix === undefined ? undefined : PROBE_BY_TOKEN_PREFIX[prefix]
}

/** Whether the saved login's token still works on its server. Any answer other than
 * "works" or "gone" (a 5xx, a network error) is thrown, not guessed. A token of a kind this
 * version does not know is not one it can keep using, so it counts as gone. */
export async function savedLoginIsLive(ctx: CommandContext): Promise<boolean> {
  let bearer: string
  try {
    bearer = await (await ctx.get(token)).get()
  } catch (err) {
    if (isGone(err)) return false
    throw err
  }
  const probe = probeFor(bearer)
  if (probe === undefined) return false
  try {
    await (await ctx.get(http)).request(() => probe)
    return true
  } catch (err) {
    if (isGone(err)) return false
    throw err
  }
}
