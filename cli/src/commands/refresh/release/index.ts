import type { CommandContext } from '@/plugins/base'
import { z } from 'zod'
import { runSignal } from '@/plugins/commands/cancel'
import { Command } from '@/plugins/commands/command'
import { releases } from '@/plugins/releases'
import { upgradeNotice } from '@/plugins/upgrade-notice'

const INPUT = z.object({})

// What the update notice starts in the background; `upgrade --dry-run` stays read-only.
export default class ReleaseRefresh extends Command<typeof INPUT> {
  static override summary = 'Record the latest release for the update notice'
  static override effect = 'write' as const
  static override input = INPUT
  static override hidden = true

  async run(_input: z.infer<typeof INPUT>, ctx: CommandContext) {
    const release = await (await ctx.get(releases)).release(undefined, runSignal())
    if (release !== null) await (await ctx.get(upgradeNotice)).record(release.version)
    return { latest: release?.version ?? null }
  }
}
