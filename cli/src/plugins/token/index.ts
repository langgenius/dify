import type { Login } from '@/plugins/session'
import type { StorageMode } from '@/store/store'
import type { TokenStore } from '@/store/token-store'
import { join } from 'node:path'
import { notLoggedIn } from '@/errors/base'
import { definePlugin } from '@/kernel/plugin'
import { env } from '@/plugins/env'
import { io } from '@/plugins/io'
import { session } from '@/plugins/session'
import { localFile } from '@/store/local-file'
import { detectTokenStore, getTokenStore } from '@/store/manager'
import { TOKENS_SCHEMA } from '@/store/token-store'
import { bareHost } from '@/util/host'

export const TOKENS_FILE_NAME = 'tokens.yml'

export type DetectOptions = Readonly<{ skipKeyring: boolean }>

export type TokenService = {
  readonly get: () => Promise<string>
  readonly write: (login: Login, bearer: string) => Promise<void>
  readonly remove: (login: Login) => Promise<void>
  readonly detect: (opts: DetectOptions) => Promise<StorageMode>
}

function loginKey(login: Login): string {
  return JSON.stringify([login.server, login.email, login.deviceId])
}

export const token = definePlugin({
  name: 'token',
  needs: [env, session, io],
  build: async (ctx): Promise<TokenService> => {
    const { token: envToken, configDir } = await ctx.get(env)
    const sessionService = await ctx.get(session)
    const file = localFile(
      join(configDir, TOKENS_FILE_NAME),
      TOKENS_SCHEMA,
      (await ctx.get(io)).notice,
    )

    // Another difyctl sharing the config dir can save a new login while this one runs, so the
    // cached bearer is only reused while it belongs to the saved login.
    let cached: { login: string; bearer: string } | undefined

    const store = (login: Login): TokenStore =>
      getTokenStore(login.tokenStorage, { file, deviceId: login.deviceId })

    return {
      get: async () => {
        if (envToken !== undefined) return envToken
        const login = await sessionService.require()
        if (cached?.login !== loginKey(login))
          cached = {
            login: loginKey(login),
            bearer: await store(login).read(bareHost(login.server), login.email),
          }
        if (cached.bearer === '') throw notLoggedIn()
        return cached.bearer
      },
      write: async (login: Login, bearer: string) => {
        await store(login).write(bareHost(login.server), login.email, bearer)
        cached = { login: loginKey(login), bearer }
      },
      remove: async (login: Login) => {
        await store(login).remove(bareHost(login.server), login.email)
        cached = { login: loginKey(login), bearer: '' }
      },
      detect: async (opts) => (await detectTokenStore({ ...opts, file })).mode,
    }
  },
})
