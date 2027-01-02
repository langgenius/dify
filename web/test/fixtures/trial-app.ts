import type { TrialAppDetailResponse } from '@dify/contracts/api/console/trial-apps/types.gen'
import { zTrialAppDetailResponse } from '@dify/contracts/api/console/trial-apps/zod.gen'
import { createAppDetailFixture, createAppModelConfigFixture, createAppSiteFixture } from './app'

export function createTrialAppDetailFixture(overrides: Partial<TrialAppDetailResponse> = {}) {
  return zTrialAppDetailResponse.parse({
    ...createAppDetailFixture(),
    site: createAppSiteFixture(),
    model_config: createAppModelConfigFixture({
      model: { provider: 'openai', name: 'gpt-4', mode: 'chat' },
    }),
    ...overrides,
  })
}
