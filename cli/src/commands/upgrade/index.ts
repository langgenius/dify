import type { CommandContext } from '@/plugins/base'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { z } from 'zod'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { runSignal } from '@/plugins/commands/cancel'
import { Command } from '@/plugins/commands/command'
import { ENV } from '@/plugins/env'
import { io } from '@/plugins/io'
import { NO_NOTICE_ENV } from '@/plugins/upgrade-notice'
import { env, execPath, isCompiledBinary, runFile } from '@/sys'
import { installer } from '@/upgrade/install'
import { releaseSource } from '@/upgrade/source'
import { runUpgrade } from '@/upgrade/upgrade'
import { versionInfo } from '@/version/info'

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

const STABLE = 'stable'
const PROBE_TIMEOUT_MS = 10_000
const PROBE_DIR_PREFIX = 'difyctl-probe-'
const SKILL_REMINDER = 'run `difyctl install skills <skills root>` to refresh the skill'

// The staged binary runs `version` with a throwaway config dir, no env login and no
// update notice, so the start check never talks to a Dify server or the release host.
async function probe(file: string, signal: AbortSignal): Promise<void> {
  const configDir = await mkdtemp(join(tmpdir(), PROBE_DIR_PREFIX))
  const probeEnv: NodeJS.ProcessEnv = {
    ...env(),
    [ENV.ConfigDir]: configDir,
    [NO_NOTICE_ENV]: '1',
  }
  for (const name of [ENV.Server, ENV.Token, ENV.WorkspaceId]) delete probeEnv[name]
  try {
    await runFile(file, ['version'], { env: probeEnv, timeoutMs: PROBE_TIMEOUT_MS, signal })
  } finally {
    // A temp folder Windows still holds says nothing about the build.
    await rm(configDir, { recursive: true, force: true }).catch(() => {})
  }
}

function refuse(input: z.infer<typeof INPUT>): BaseError | undefined {
  if (!isCompiledBinary())
    return new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: 'only a released difyctl binary can upgrade itself',
      hint: 'this difyctl runs from source; pull and rebuild it instead',
    })
  if (input.version === undefined && versionInfo.channel !== STABLE)
    return new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: `this is a ${versionInfo.channel} build, which has no newer stable build to follow`,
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
    const refusal = refuse(input)
    if (refusal !== undefined) throw refusal
    const path = execPath()
    const streams = await ctx.get(io)
    const result = await runUpgrade(
      { version: input.version, dryRun: input.dry_run },
      {
        current: versionInfo.version,
        source: releaseSource(),
        installer: installer(path),
        probe,
        notice: streams.notice,
        signal: runSignal(),
      },
    )
    if (result.updated) streams.notice(SKILL_REMINDER)
    return { ...result, path }
  }
}
