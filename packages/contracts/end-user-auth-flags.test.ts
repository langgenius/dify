import { describe, expect, it } from 'vite-plus/test'
import { zGetFeaturesResponse } from './generated/api/console/features/zod.gen.ts'

describe('Console EndUser auth configuration contract', () => {
  it.each([false, true])('preserves Console configuration availability: %s', (enabled) => {
    expect(
      zGetFeaturesResponse.parse({ end_user_auth_enabled: enabled, workflow_max_tree_depth: null }),
    ).toMatchObject({
      end_user_auth_enabled: enabled,
    })
  })

  it('does not infer Console availability from WebApp policies or a missing flag', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        workflow_max_tree_depth: null,
        account_login_enabled: true,
        allow_anonymous_end_user_auth: true,
      }).success,
    ).toBe(false)
  })

  it.each([null, 'true', 'false', 0, 1])('rejects a non-boolean Console flag: %j', (value) => {
    expect(
      zGetFeaturesResponse.safeParse({
        end_user_auth_enabled: value,
        workflow_max_tree_depth: null,
      }).success,
    ).toBe(false)
  })
})
