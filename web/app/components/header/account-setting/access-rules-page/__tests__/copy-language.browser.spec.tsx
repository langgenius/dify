import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/ja-JP/common.json'
import permission from '@/i18n/locales/ja-JP/permission.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import AccessRuleRowMenu from '../access-rule-row-menu'

vi.unmock('react-i18next')

const builtInRule = createAccessPolicyFixture({
  id: '0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d',
  policy_key: 'agent.can_edit',
  name: 'コンテンツ編集',
  is_builtin: true,
  category: 'global_system_default',
})
const copiedRule = createAccessPolicyFixture({
  id: '1b2c3d4e-5f6a-4b7c-9d8e-0f1a2b3c4d5e',
  policy_key: 'agent.can_edit.copy.1',
  name: 'コンテンツ編集 copy',
})
const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        rbac: { accessPolicies: { byPolicyId: { copy: { post: async () => copiedRule } } } },
      },
    },
  },
})

it('copies a permission set in the language the user is viewing', async () => {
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
        <AccessRuleRowMenu rule={builtInRule} onDelete={() => {}} />
      </Providers>
    </I18nextProvider>,
  )

  await screen.getByRole('button', { name: common['operation.moreActions'] }).click()
  await screen.getByRole('menuitem', { name: permission['common.duplicateAction'] }).click()

  await expect
    .poll(() => fake.console.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post)
    .toHaveBeenCalledExactlyOnceWith({
      params: { policy_id: builtInRule.id },
      query: { language: 'ja' },
    })
})
