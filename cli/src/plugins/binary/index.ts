import type { Channel } from '@/version/info'
import { definePlugin } from '@/kernel/plugin'
import { execPath, isCompiledBinary, spawnDetached } from '@/sys'
import { versionInfo } from '@/version/info'

const STABLE: Channel = 'stable'

// The difyctl that is running.
export type BinaryService = Readonly<{
  version: string
  channel: Channel
  compiled: boolean
  path: string
  followsStable: boolean
  /** Starts another copy in the background and returns at once. */
  start: (args: readonly string[]) => void
}>

export const binary = definePlugin({
  name: 'binary',
  needs: [],
  build: (): BinaryService => {
    const { version, channel } = versionInfo
    const compiled = isCompiledBinary()
    const path = execPath()
    return Object.freeze({
      version,
      channel,
      compiled,
      path,
      followsStable: compiled && channel === STABLE,
      start: (args) => spawnDetached(path, args),
    })
  },
})
