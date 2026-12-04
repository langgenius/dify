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
import { upgradeNotice } from '@/plugins/upgrade-notice'
import { arch, env, execPath, getEnv, isCompiledBinary, platform, runFile } from '@/sys'
import { githubReleases, RELEASE_BASE_ENV, releaseTarget } from '@/upgrade/github'
import { installer, sweepOld } from '@/upgrade/install'
import { runUpgrade } from '@/upgrade/upgrade'
import { versionInfo } from '@/version/info'

const INPUT = z.object({
  check: z
    .boolean()
    .default(false)
    .describe('Only report whether a newer build exists; download nothing'),
  version: z
    .string()
    .regex(/^\d+\.\d+\.\d+(?:-[0-9A-Z.]+)?$/i, 'expected a version like 1.21.0')
    .optional()
    .describe('Install exactly this version, newer, older or the same one'),
})

const STABLE = 'stable'
const PROBE_TIMEOUT_MS = 10_000
const PROBE_DIR_PREFIX = 'difyctl-probe-'
const SKILL_REMINDER = 'run `difyctl install skills <skills root>` to refresh the skill'

// The staged binary runs `version` with a throwaway config dir and no env login, so
// the start check never waits on a Dify server.
async function probe(file: string): Promise<void> {
  const configDir = await mkdtemp(join(tmpdir(), PROBE_DIR_PREFIX))
  const probeEnv: NodeJS.ProcessEnv = { ...env(), [ENV.ConfigDir]: configDir }
  for (const name of [ENV.Server, ENV.Token, ENV.WorkspaceId]) delete probeEnv[name]
  try {
    await runFile(file, ['version'], { env: probeEnv, timeoutMs: PROBE_TIMEOUT_MS })
  } finally {
    await rm(configDir, { recursive: true, force: true })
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
      hint: 'pass --version <v> to install a stable release',
    })
  return undefined
}

export default class Upgrade extends Command<typeof INPUT> {
  static override summary = 'Replace this difyctl with the latest released build'
  static override effect = 'write' as const
  static override input = INPUT
  static override examples = [
    { title: 'Upgrade to the latest release', input: {} },
    { title: 'Check without downloading', input: { check: true } },
    { title: 'Go back to an earlier version', input: { version: '1.20.0' } },
  ]

  async run(input: z.infer<typeof INPUT>, ctx: CommandContext) {
    const refusal = refuse(input)
    if (refusal !== undefined) throw refusal
    const path = execPath()
    await sweepOld(path)
    const streams = await ctx.get(io)
    const source = githubReleases({
      base: getEnv(RELEASE_BASE_ENV),
      target: releaseTarget(platform(), arch()),
    })
    const result = await runUpgrade(
      { version: input.version, check: input.check },
      {
        current: versionInfo.version,
        source,
        installer: installer(path),
        probe,
        record: (await ctx.get(upgradeNotice)).record,
        notice: streams.notice,
        signal: runSignal(),
      },
    )
    if (result.updated) streams.notice(SKILL_REMINDER)
    return { ...result, path }
  }
}
