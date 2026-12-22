import type { consoleClient } from '@/service/console'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/ja-JP/common.json'
import permission from '@/i18n/locales/ja-JP/permission.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import AccessRuleRowMenu from '../access-rule-row-menu'

vi.unmock('react-i18next')

const api = vi.hoisted(() => ({
  copy: vi.fn<typeof consoleClient.workspaces.current.rbac.accessPolicies.byPolicyId.copy.post>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.rbac.accessPolicies.byPolicyId.copy.post': api.copy,
    }),
  }
})

const builtInRule = createAccessPolicyFixture({
  id: 'built-in-rule',
  policy_key: 'agent.can_edit',
  name: 'コンテンツ編集',
  is_builtin: true,
  category: 'global_system_default',
})
const copiedRule = createAccessPolicyFixture({
  id: 'copied-rule',
  policy_key: 'agent.can_edit.copy.1',
  name: 'コンテンツ編集 copy',
})

it('copies a permission set in the language the user is viewing', async () => {
  api.copy.mockReset().mockResolvedValue(copiedRule)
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
        <AccessRuleRowMenu rule={builtInRule} />
      </Providers>
    </I18nextProvider>,
  )

  await screen.getByRole('button', { name: common['operation.moreActions'] }).click()
  await screen.getByRole('menuitem', { name: permission['common.duplicateAction'] }).click()

  await expect
    .poll(() => api.copy)
    .toHaveBeenCalledExactlyOnceWith({
      params: { policy_id: builtInRule.id },
      query: { language: 'ja' },
    })
})
