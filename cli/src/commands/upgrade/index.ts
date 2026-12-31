import type { CommandContext } from '@/plugins/base'
import type { BinaryService } from '@/plugins/binary'
import { z } from 'zod'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { binary } from '@/plugins/binary'
import { runSignal } from '@/plugins/commands/cancel'
import { Command } from '@/plugins/commands/command'
import { io } from '@/plugins/io'
import { releases } from '@/plugins/releases'
import { installer } from '@/upgrade/install'
import { runUpgrade } from '@/upgrade/upgrade'

const INPUT = z.object({
  version: z
    .string()
    .regex(/^\d+\.\d+\.\d+(?:-[0-9A-Z.]+)?$/i, 'expected a version like 1.21.0')
    .optional()
    .describe('Install exactly this version, newer, older or the same one'),
  dry_run: z
    .boolean()
    .default(false)
    .describe('Only report what would change; download and write nothing'),
})

const SKILL_REMINDER = 'run `difyctl install skills <skills root>` to refresh the skill'

function refuse(self: BinaryService, version: string | undefined): BaseError | undefined {
  if (!self.compiled)
    return new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: 'only a released difyctl binary can upgrade itself',
      hint: 'this difyctl runs from source; pull and rebuild it instead',
    })
  if (version === undefined && !self.followsStable)
    return new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: `this is a ${self.channel} build, which has no newer stable build to follow`,
      hint: 'pass a version, as in `difyctl upgrade 1.21.0`, to install a stable release',
    })
  return undefined
}

export default class Upgrade extends Command<typeof INPUT> {
  static override summary = 'Replace this difyctl with the latest released build'
  static override effect = 'write' as const
  static override input = INPUT
  static override positional = ['version'] as const
  static override examples = [
    { title: 'Upgrade to the latest release', input: {} },
    { title: 'See what would change without downloading', input: { dry_run: true } },
    { title: 'Go back to an earlier version', input: { version: '1.20.0' } },
  ]

  async run(input: z.infer<typeof INPUT>, ctx: CommandContext) {
    const self = await ctx.get(binary)
    const refusal = refuse(self, input.version)
    if (refusal !== undefined) throw refusal
    const streams = await ctx.get(io)
    const result = await runUpgrade(
      { version: input.version, dryRun: input.dry_run },
      {
        current: self.version,
        source: await ctx.get(releases),
        installer: installer(self.path),
        notice: streams.notice,
        signal: runSignal(),
      },
    )
    if (result.updated) streams.notice(SKILL_REMINDER)
    return { ...result, path: self.path }
  }
}
