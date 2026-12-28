import type { CodeResponse, PollRequest, PollResult, PollSuccess } from './device-api'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { isCancelled } from '@/plugins/commands/cancel'
import { DEFAULT_CLIENT_ID } from './device-api'

export const DEFAULT_INTERVAL_MS = 5_000
export const MAX_INTERVAL_MS = 60_000
export const POLL_RETRY_ATTEMPTS = 5
export const POLL_RETRY_INITIAL_MS = 1_000
export const POLL_RETRY_CAP_MS = 16_000

const CANCELLED_MESSAGE = 'cancelled'
const SUPERSEDED_MESSAGE =
  'a later login approved for this config dir replaced this one before it was collected; nothing was saved'

export type Clock = {
  sleepMs: (ms: number) => Promise<void>
  isCancelled: () => boolean
}

export type DeviceFlowApiSubset = {
  pollOnce: (req: PollRequest) => Promise<PollResult>
}

export type AwaitOptions = {
  clock: Clock
  clientId?: string
  /** Wraps each poll request. The poll that collects an approval mints the token, so a
   * caller that saves the token inside this wrapper saves in the order tokens were minted. */
  around?: (poll: () => Promise<PollResult>) => Promise<PollResult>
}

export async function awaitAuthorization(
  api: DeviceFlowApiSubset,
  code: CodeResponse,
  opts: AwaitOptions,
): Promise<PollSuccess> {
  if (code.device_code === '') throw expired()

  const baseInterval = code.interval > 0 ? code.interval * 1000 : DEFAULT_INTERVAL_MS
  let interval = baseInterval
  const req = pollRequest(code.device_code, opts)

  while (true) {
    if (opts.clock.isCancelled()) throw cancelledError()
    const result = await pollWithRetry(api, req, opts)
    const success = settle(result)
    if (success !== undefined) return success
    if (result.status === 'slow_down') interval = Math.min(interval * 2, MAX_INTERVAL_MS)
    await opts.clock.sleepMs(interval)
    if (opts.clock.isCancelled()) throw cancelledError()
  }
}

export async function pollAuthorization(
  api: DeviceFlowApiSubset,
  deviceCode: string,
  opts: AwaitOptions,
): Promise<PollSuccess | undefined> {
  return settle(await pollWithRetry(api, pollRequest(deviceCode, opts), opts))
}

function pollRequest(deviceCode: string, opts: AwaitOptions): PollRequest {
  return { device_code: deviceCode, client_id: opts.clientId ?? DEFAULT_CLIENT_ID }
}

function settle(result: PollResult): PollSuccess | undefined {
  switch (result.status) {
    case 'approved':
      return result.success
    case 'pending':
    case 'slow_down':
      return undefined
    case 'expired':
      throw expired()
    case 'denied':
      throw new BaseError({
        code: ErrorCode.AccessDenied,
        message: 'authorization denied',
      })
    case 'superseded':
      throw new BaseError({
        code: ErrorCode.AuthExpired,
        message: SUPERSEDED_MESSAGE,
      })
    case 'retry_5xx':
      throw new BaseError({
        code: ErrorCode.ServerError,
        message: 'device-flow poll unavailable after retries',
      })
  }
}

async function pollWithRetry(
  api: DeviceFlowApiSubset,
  req: PollRequest,
  opts: AwaitOptions,
): Promise<PollResult> {
  const { clock } = opts
  const poll = () => api.pollOnce(req)
  let backoff = POLL_RETRY_INITIAL_MS
  for (let attempt = 1; attempt <= POLL_RETRY_ATTEMPTS; attempt++) {
    if (clock.isCancelled()) throw cancelledError()
    const result = await (opts.around === undefined ? poll() : opts.around(poll))
    if (clock.isCancelled()) throw cancelledError()
    if (result.status !== 'retry_5xx') return result
    if (attempt === POLL_RETRY_ATTEMPTS) break
    await clock.sleepMs(backoff)
    backoff = Math.min(backoff * 2, POLL_RETRY_CAP_MS)
  }
  return { status: 'retry_5xx' }
}

function expired(): BaseError {
  return new BaseError({
    code: ErrorCode.AuthExpired,
    message: 'code expired before authorization',
  })
}

// Ctrl-C during the wait is neither an expiry nor a usage mistake: the code is still
// good, the operator just stopped waiting for it.
function cancelledError(): BaseError {
  return new BaseError({ code: ErrorCode.Unknown, message: CANCELLED_MESSAGE })
}

export function realClock(): Clock {
  return {
    async sleepMs(ms) {
      await new Promise<void>((r) => setTimeout(r, ms))
    },
    isCancelled,
  }
}
