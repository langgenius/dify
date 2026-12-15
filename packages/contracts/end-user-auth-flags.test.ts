import { describe, expect, it } from 'vite-plus/test'
import { zGetFeaturesResponse } from './generated/api/console/features/zod.gen.ts'

describe('Console EndUser auth configuration contract', () => {
  it.each([
    [false, true],
    [true, false],
  ])('preserves independent EndUser availability: %s and %s', (toolAuth, accountLogin) => {
    expect(
      zGetFeaturesResponse.parse({
        end_user_auth_enabled: toolAuth,
        webapp_account_login_enabled: accountLogin,
        workflow_max_tree_depth: null,
      }),
    ).toMatchObject({
      end_user_auth_enabled: toolAuth,
      webapp_account_login_enabled: accountLogin,
    })
  })

  it('does not infer Console availability from WebApp policies or a missing flag', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        webapp_account_login_enabled: true,
        workflow_max_tree_depth: null,
        account_login_enabled: true,
        allow_anonymous_end_user_auth: true,
      }).success,
    ).toBe(false)
  })

  it('requires Web App Account login availability even when tool auth is enabled', () => {
    expect(
      zGetFeaturesResponse.safeParse({
        end_user_auth_enabled: true,
        workflow_max_tree_depth: null,
      }).success,
    ).toBe(false)
  })

  it.each([null, 'true', 'false', 0, 1])('rejects a non-boolean Console flag: %j', (value) => {
    expect(
      zGetFeaturesResponse.safeParse({
        end_user_auth_enabled: value,
        webapp_account_login_enabled: true,
        workflow_max_tree_depth: null,
      }).success,
    ).toBe(false)
  })
})
