import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/ja-JP/common.json'
import permission from '@/i18n/locales/ja-JP/permission.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import AccessRuleRowMenu from '../access-rule-row-menu'

vi.unmock('react-i18next')

it('copies a permission set in the language the user is viewing', async () => {
  const rule = createAccessPolicyFixture({
    id: '0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d',
    name: 'コンテンツ編集',
    is_builtin: true,
  })
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: { rbac: { accessPolicies: { byPolicyId: { copy: { post: async () => rule } } } } },
      },
    },
  })
  onTestFinished(fake)
  const i18n = createInstance()
  await i18n.init({
    lng: 'ja-JP',
    resources: { 'ja-JP': { common, permission } },
    keySeparator: false,
  })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const screen = await render(
    <I18nextProvider i18n={i18n}>
      <Providers>
        <AccessRuleRowMenu rule={rule} onDelete={() => {}} />
      </Providers>
    </I18nextProvider>,
  )

  await screen.getByRole('button', { name: common['operation.moreActions'] }).click()
  await screen.getByRole('menuitem', { name: permission['common.duplicateAction'] }).click()

  await expect
    .poll(() => fake.console.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post)
    .toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ params: { policy_id: rule.id }, query: { language: 'ja' } }),
    )
})
