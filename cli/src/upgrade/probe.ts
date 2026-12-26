import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { ENV } from '@/plugins/env'
import { env, runFile } from '@/sys'

const PROBE_ARGS = ['version'] as const
const PROBE_TIMEOUT_MS = 10_000
const PROBE_DIR_PREFIX = 'difyctl-probe-'

// Starts `file` once with a throwaway config dir, no env login and no update notice,
// so the start check never talks to a Dify server or the release host.
export async function probe(file: string, signal: AbortSignal): Promise<void> {
  const configDir = await mkdtemp(join(tmpdir(), PROBE_DIR_PREFIX))
  const probeEnv: NodeJS.ProcessEnv = {
    ...env(),
    [ENV.ConfigDir]: configDir,
    [ENV.NoUpdateNotifier]: '1',
  }
  for (const name of [ENV.Server, ENV.Token, ENV.WorkspaceId]) delete probeEnv[name]
  try {
    await runFile(file, PROBE_ARGS, { env: probeEnv, timeoutMs: PROBE_TIMEOUT_MS, signal })
  } finally {
    // A temp folder Windows still holds says nothing about the build.
    await rm(configDir, { recursive: true, force: true }).catch(() => {})
  }
}
