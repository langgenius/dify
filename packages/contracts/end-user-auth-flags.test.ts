import { zGetFeaturesResponse } from '@dify/contracts/api/console/features/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

const workflowAgentFeatures = {
  workflow_agent_text_variable_character_limit: 4000,
  workflow_max_tree_depth: null,
}

describe('Console EndUser auth configuration contract', () => {
  it.each([
    [false, true],
    [true, false],
  ])('preserves independent EndUser availability: %s and %s', (toolAuth, accountLogin) => {
    expect(
      zGetFeaturesResponse.parse({
        ...workflowAgentFeatures,
        end_user_auth_enabled: toolAuth,
        webapp_account_login_enabled: accountLogin,
      }),
    ).toMatchObject({
      ...workflowAgentFeatures,
      end_user_auth_enabled: toolAuth,
      webapp_account_login_enabled: accountLogin,
    })
  })

  it('does not infer Console availability from WebApp policies or a missing flag', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowAgentFeatures,
        webapp_account_login_enabled: true,
        account_login_enabled: true,
        allow_anonymous_end_user_auth: true,
      }).success,
    ).toBe(false)
  })

  it('requires Web App Account login availability even when tool auth is enabled', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowAgentFeatures,
        end_user_auth_enabled: true,
      }).success,
    ).toBe(false)
  })

  it.each([null, 'true', 'false', 0, 1])('rejects a non-boolean Console flag: %j', (value) => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowAgentFeatures,
        end_user_auth_enabled: value,
        webapp_account_login_enabled: true,
      }).success,
    ).toBe(false)
  })
})
