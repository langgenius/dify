import type { ConfigEnv, UserConfig } from 'vite-plus'
import { cloudflare } from '@cloudflare/vite-plugin'
import { defineConfig, mergeConfig } from 'vite-plus'
import { createWorker } from './cloudflare.worker.ts'
import baseConfig from './vite.config.ts'

export default defineConfig((env: ConfigEnv) => {
  const base: UserConfig = baseConfig(env)
  return mergeConfig(base, {
    build: { sourcemap: false },
    plugins: [
      cloudflare({
        config: (loaded) => ({ ...loaded, worker: createWorker() }),
      }),
    ],
  })
})
