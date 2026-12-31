import type { ReleaseSource } from '@/upgrade/upgrade'
import { definePlugin } from '@/kernel/plugin'
import { arch, getEnv, platform } from '@/sys'
import { githubReleases, RELEASE_BASE_ENV, releaseTarget } from '@/upgrade/github'

// The one place that picks where builds come from; another registry replaces this call.
export const releases = definePlugin({
  name: 'releases',
  needs: [],
  build: (): ReleaseSource =>
    githubReleases({
      base: getEnv(RELEASE_BASE_ENV),
      target: releaseTarget(platform(), arch()),
    }),
})
