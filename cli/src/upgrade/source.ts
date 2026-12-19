import type { ReleaseSource } from './upgrade'
import { arch, getEnv, platform } from '@/sys'
import { githubReleases, RELEASE_BASE_ENV, releaseTarget } from './github'

// The one place that picks where builds come from; another registry replaces this line.
export function releaseSource(): ReleaseSource {
  return githubReleases({
    base: getEnv(RELEASE_BASE_ENV),
    target: releaseTarget(platform(), arch()),
  })
}
