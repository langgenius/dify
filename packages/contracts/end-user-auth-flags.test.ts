import { describe, expect, it } from 'vite-plus/test'
import { zGetFeaturesResponse } from './generated/api/console/features/zod.gen.ts'

const workflowFeatures = {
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
        ...workflowFeatures,
        end_user_auth_enabled: toolAuth,
        webapp_account_login_enabled: accountLogin,
      }),
    ).toMatchObject({
      ...workflowFeatures,
      end_user_auth_enabled: toolAuth,
      webapp_account_login_enabled: accountLogin,
    })
  })

  it('does not infer Console availability from WebApp policies or a missing flag', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowFeatures,
        webapp_account_login_enabled: true,
        account_login_enabled: true,
        allow_anonymous_end_user_auth: true,
      }).success,
    ).toBe(false)
  })

  it('requires Web App Account login availability even when tool auth is enabled', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowFeatures,
        end_user_auth_enabled: true,
      }).success,
    ).toBe(false)
  })

  it.each([null, 'true', 'false', 0, 1])('rejects a non-boolean Console flag: %j', (value) => {
    expect(
      zGetFeaturesResponse.safeParse({
        ...workflowFeatures,
        end_user_auth_enabled: value,
        webapp_account_login_enabled: true,
      }).success,
    ).toBe(false)
  })
})
