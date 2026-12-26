import type { PollSuccess } from '@/auth/device-api'
import type { AwaitOptions } from '@/auth/device-flow'
import type { Pending, PendingLoginStore } from '@/auth/pending-login'
import type { CommandContext } from '@/plugins/base'
import type { Login as SavedLogin } from '@/plugins/session'
import type { Hint } from '@/protocol/hint'
import { z } from 'zod'
import { deviceApi } from '@/auth/device-api'
import { awaitAuthorization, pollAuthorization, realClock } from '@/auth/device-flow'
import { deviceLabel, installationId } from '@/auth/installation'
import { savedLoginIsLive } from '@/auth/liveness'
import { withLoginFlowLock } from '@/auth/login-flow-lock'
import { assertNotEnvLogin, revokeAndClearSession } from '@/auth/logout'
import { pendingLoginStore } from '@/auth/pending-login'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { errorMessage } from '@/errors/message'
import { Command } from '@/plugins/commands/command'
import { io } from '@/plugins/io'
import { session } from '@/plugins/session'
import { token, TOKENS_FILE_NAME } from '@/plugins/token'
import { decideOpen, OpenDecision, openUrl, realEnv } from '@/util/browser'
import { resolveHost, validateVerificationURI } from '@/util/host'

const INPUT = z.object({
  server: z
    .string()
    .trim()
    .optional()
    .describe('Dify server base URL. Required to start a login; there is no default'),
  no_browser: z
    .boolean()
    .default(false)
    .describe('Do not open a browser; print the URL and code for the user'),
  no_keyring: z
    .boolean()
    .default(false)
    .describe(
      `Keep the token in ${TOKENS_FILE_NAME} under the config dir instead of the OS keyring. Use in a sandbox, with DIFY_CONFIG_DIR on persistent storage`,
    ),
  insecure: z
    .boolean()
    .default(false)
    .describe('Skip TLS verification and allow http:// (local dev only)'),
  no_wait: z
    .boolean()
    .default(false)
    .describe('Print the URL and code, save the pending login, and exit without waiting'),
  resume: z
    .boolean()
    .default(false)
    .describe(
      'Check a login started with --no-wait once. Prints status pending until the user approves. With no pending login, prints the saved login, or fails with not_logged_in',
    ),
  force: z
    .boolean()
    .default(false)
    .describe(
      'Start a new login even when the saved login to this server still works. The new login replaces it for every difyctl that shares this config dir',
    ),
})

const PENDING_STATUS = 'pending'
const FINAL_POLL_ERRORS: readonly string[] = [ErrorCode.AuthExpired, ErrorCode.AccessDenied]

const ENV_LOGIN_MESSAGE = 'unset DIFY_TOKEN to log in interactively'
const NO_EMAIL_MESSAGE = 'login response carries no account or subject email'
const NO_SERVER_MESSAGE = 'pass --server <url>: the Dify server to log in to'
const NO_SERVER_HINT = 'ask the user which server; Dify Cloud is https://cloud.dify.ai'
const PREVIOUS_CLEANUP_FAILED_PREFIX = 'could not clear the previous login: '
const LOGIN_OP = 'login'
const FORCE_LOGIN_SUMMARY =
  'Log in as another account. This replaces the login for every difyctl that uses this config dir; their running commands fail until they pick up the new login'

// A present-but-empty email is the same as absent: neither account.email nor
// subject_email is meaningful until it has a value.
function meaningfulEmail(value: string | undefined): string | undefined {
  return value === undefined || value === '' ? undefined : value
}

export default class Login extends Command<typeof INPUT> {
  static override summary =
    'Log in via the OAuth device flow. Agents: use --no-wait, then --resume after the user approves'
  static override effect = 'write' as const
  static override input = INPUT
  static override examples = [
    {
      title: 'Agent: start without waiting, give the user the url and code, then end the turn',
      input: { server: 'https://dify.example.com', no_browser: true, no_wait: true },
    },
    {
      title: 'Agent in a sandbox: add --no-keyring and point DIFY_CONFIG_DIR at persistent storage',
      input: {
        server: 'https://dify.example.com',
        no_browser: true,
        no_wait: true,
        no_keyring: true,
      },
    },
    {
      title: 'Finish a --no-wait login once the user says they approved',
      input: { resume: true },
    },
  ]

  async run(input: z.infer<typeof INPUT>, ctx: CommandContext) {
    const pendingLogin = await pendingLoginStore(ctx)
    if (input.resume) return resume(ctx, pendingLogin)

    const sessionService = await ctx.get(session)
    assertNotEnvLogin(sessionService.fromEnv, ENV_LOGIN_MESSAGE)
    if (input.server === undefined || input.server === '')
      throw new BaseError({
        code: ErrorCode.UsageMissingArg,
        message: NO_SERVER_MESSAGE,
        hint: NO_SERVER_HINT,
      })

    const server = resolveHost({ raw: input.server, insecure: input.insecure })
    const streams = await ctx.get(io)
    const saved = await sessionService.current()
    // A new login would replace the saved one for every difyctl sharing this config dir.
    if (!input.force && saved?.server === server && (await savedLoginIsLive(ctx))) {
      streams.notice(`already logged in as ${saved.email}; pass --force to log in again`)
      return { ...loginReport(saved), hints: [forceLoginHint(saved)] }
    }

    const api = deviceApi(server, { insecure: input.insecure })
    const code = await api.requestCode({ device_label: deviceLabel(await installationId(ctx)) })
    // Checked before it is printed: a URI difyctl would refuse to open is one the
    // operator should not be invited to paste either.
    validateVerificationURI(code.verification_uri, input.insecure)
    streams.notice(`open ${code.verification_uri}`)
    streams.notice(`code ${code.user_code}`)

    const decision = decideOpen(realEnv(), input.no_browser)
    if (decision === OpenDecision.Auto) await openUrl(code.verification_uri)

    const pending: Pending = {
      server,
      insecure: input.insecure,
      no_keyring: input.no_keyring,
      device_code: code.device_code,
    }
    if (input.no_wait) {
      await pendingLogin.save(pending)
      return {
        status: PENDING_STATUS,
        verification_uri: code.verification_uri,
        user_code: code.user_code,
        expires_in: code.expires_in,
      }
    }

    await pendingLogin.clear()
    await awaitAuthorization(api, code, { clock: realClock(), around: savingPoll(ctx, pending) })
    return loginReport(await sessionService.require())
  }
}

function loginReport(login: SavedLogin) {
  return {
    server: login.server,
    email: login.email,
    account: login.account,
    workspace_id: login.workspaceId,
  }
}

function forceLoginHint(saved: SavedLogin): Hint {
  const input: Record<string, unknown> = { server: saved.server, force: true }
  if (saved.insecure) input.insecure = true
  return { summary: FORCE_LOGIN_SUMMARY, op: LOGIN_OP, input }
}

// Runs only once the new token is in hand, so an abandoned login keeps the old one. The server
// has already minted the new token, so a failed local cleanup only warns.
async function replacePrevious(ctx: CommandContext): Promise<void> {
  const previous = await (await ctx.get(session)).current()
  if (previous === null) return
  const streams = await ctx.get(io)
  try {
    await revokeAndClearSession(ctx, previous)
  } catch (err) {
    streams.notice(`${PREVIOUS_CLEANUP_FAILED_PREFIX}${errorMessage(err)}`)
    return
  }
  streams.notice(`logged out ${previous.email} from ${previous.server}`)
}

// `get` throws not_logged_in when the saved login's token is gone from the store.
async function assertTokenSaved(ctx: CommandContext): Promise<void> {
  await (await ctx.get(token)).get()
}

async function resume(ctx: CommandContext, pendingLogin: PendingLoginStore) {
  const sessionService = await ctx.get(session)
  const pending = await pendingLogin.read()
  if (pending === null) {
    const current = await sessionService.require()
    await assertTokenSaved(ctx)
    return loginReport(current)
  }
  assertNotEnvLogin(sessionService.fromEnv, ENV_LOGIN_MESSAGE)
  const api = deviceApi(pending.server, { insecure: pending.insecure })
  let success: PollSuccess | undefined
  try {
    success = await pollAuthorization(api, pending.device_code, {
      clock: realClock(),
      around: savingPoll(ctx, pending),
    })
  } catch (err) {
    if (err instanceof BaseError && FINAL_POLL_ERRORS.includes(err.code))
      await pendingLogin.clearIf(pending.device_code)
    throw err
  }
  if (success === undefined) return { status: PENDING_STATUS }
  await pendingLogin.clearIf(pending.device_code)
  return loginReport(await sessionService.require())
}

// The poll that collects an approval mints the token and makes the previous token on this
// device label stop working. Holding one lock from that poll until the save means logins
// sharing this config dir save in the order the server minted, so the saved token is live.
function savingPoll(ctx: CommandContext, pending: Pending): NonNullable<AwaitOptions['around']> {
  return (poll) =>
    withLoginFlowLock(ctx, async () => {
      const result = await poll()
      if (result.status === 'approved') await save(ctx, pending, result.success)
      return result
    })
}

async function save(ctx: CommandContext, pending: Pending, success: PollSuccess): Promise<void> {
  const sessionService = await ctx.get(session)
  const tokenService = await ctx.get(token)
  const tokenStorage = await tokenService.detect({ skipKeyring: pending.no_keyring })
  const email = meaningfulEmail(success.account?.email) ?? meaningfulEmail(success.subject_email)
  if (email === undefined) {
    throw new BaseError({ code: ErrorCode.ServerError, message: NO_EMAIL_MESSAGE })
  }

  const login: SavedLogin = {
    server: pending.server,
    email,
    account: success.account ?? null,
    workspaceId: success.default_workspace_id ?? null,
    tokenStorage,
    insecure: pending.insecure,
    deviceId: await installationId(ctx),
  }

  await replacePrevious(ctx)
  await sessionService.save(login)
  await tokenService.write(login, success.token)
}
