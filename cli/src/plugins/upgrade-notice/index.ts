import { join } from 'node:path'
import { z } from 'zod'
import { definePlugin } from '@/kernel/plugin'
import { config } from '@/plugins/config'
import { env } from '@/plugins/env'
import { globalFlags } from '@/plugins/global-flags'
import { io } from '@/plugins/io'
import { output, OutputMode } from '@/plugins/output'
import { localFile } from '@/store/local-file'
import { execPath, getEnv, isCompiledBinary, spawnDetached } from '@/sys'
import { isNewer } from '@/upgrade/upgrade'
import { versionInfo } from '@/version/info'

export const UPGRADE_STATE_FILE = 'upgrade.yml'
export const CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000
// Any non-empty value turns the notice off, like gh's GH_NO_UPDATE_NOTIFIER.
export const NO_NOTICE_ENV = 'DIFYCTL_NO_UPDATE_NOTIFIER'

const STABLE = 'stable'
const UPGRADE_WORD = 'upgrade'
const REFRESH_ARGS = ['refresh', 'release'] as const
const FLAG_PREFIX = '-'

const STATE_SCHEMA = z.object({
  latest: z.string().optional(),
  checked_at: z.coerce.date().optional(),
})

export type UpgradeState = z.infer<typeof STATE_SCHEMA>

export type NoticeDecision = Readonly<{ line?: string; refresh: boolean }>

export type UpgradeNoticeService = Readonly<{
  announce: () => Promise<void>
  record: (latest: string) => Promise<void>
}>

// A check time in the future (the clock moved back) counts as stale, never as fresh.
export function decide(state: UpgradeState | null, current: string, now: Date): NoticeDecision {
  const latest = state?.latest
  const age = now.getTime() - (state?.checked_at?.getTime() ?? Number.NaN)
  return {
    line:
      latest !== undefined && isNewer(latest, current)
        ? `difyctl ${latest} is available (this is ${current}); run "difyctl upgrade"`
        : undefined,
    refresh: !(age >= 0 && age < CHECK_INTERVAL_MS),
  }
}

// A broken state file is a cache miss: the next check rewrites it.
const ignore = () => {}

export const upgradeNotice = definePlugin({
  name: 'upgrade-notice',
  needs: [env, config, output, globalFlags, io],
  build: async (ctx): Promise<UpgradeNoticeService> => {
    const file = localFile(
      join((await ctx.get(env)).configDir, UPGRADE_STATE_FILE),
      STATE_SCHEMA,
      ignore,
    )

    async function wanted(): Promise<boolean> {
      if (!isCompiledBinary() || versionInfo.channel !== STABLE) return false
      if (getEnv(NO_NOTICE_ENV)) return false
      const word = (await ctx.get(globalFlags)).rest.find((token) => !token.startsWith(FLAG_PREFIX))
      if (word === UPGRADE_WORD) return false
      return (await (await ctx.get(config)).doc()).upgrade.notice
    }

    return {
      announce: async () => {
        if ((await ctx.get(output)).err !== OutputMode.Text) return
        if (!(await wanted())) return
        const now = new Date()
        const decision = decide(await file.read(), versionInfo.version, now)
        if (decision.line !== undefined) (await ctx.get(io)).notice(decision.line)
        if (!decision.refresh) return
        // Stamped first, so a check that keeps failing still runs only once a day.
        await file.update((doc) => ({ ...doc, checked_at: now }))
        spawnDetached(execPath(), REFRESH_ARGS)
      },
      record: (latest) => file.update((doc) => ({ ...doc, latest })),
    }
  },
})
