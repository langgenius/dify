import { setupFakeApi } from '@/test/fake-api'
import { createWorkspaceData, customRole, renderPage, workspaceApi } from './page-fixture'

let data: ReturnType<typeof createWorkspaceData>
setupFakeApi(() => ({ console: { workspaces: { current: workspaceApi(() => data) } } }))
beforeEach(() => {
  data = createWorkspaceData()
})

it('shows access for a role that can only create apps', async () => {
  data.roles = [{ ...customRole, permission_keys: ['app.create_and_management'] }]
  const { screen } = await renderPage()
  await expect
    .element(
      screen
        .getByRole('row', { name: /^Support/ })
        .getByRole('cell')
        .nth(0),
    )
    .toHaveTextContent('permission.level.custom+1')
})

it.each([
  {
    title: 'names the two most sensitive areas and counts the rest',
    keys: [
      'customization.manage',
      'billing.subscription.manage',
      'workspace.member.manage',
      'workspace.role.manage',
      'ip_policy.view',
    ],
    text: 'navigation.settings.memberspermission.role.tab+2',
  },
  {
    title: 'names another area when it is the only one',
    keys: ['customization.manage'],
    text: 'permissionKeys.customization.manage:{"defaultValue":"customization.manage"}',
  },
  {
    title: 'says when a role manages nothing',
    keys: ['ip_policy.view'],
    text: 'permission.role.managesNothing—',
  },
  {
    title: 'leaves out permissions that Enterprise hides',
    keys: ['ip_policy.manage'],
    text: 'permission.role.managesNothing—',
  },
])('$title', async ({ keys, text }) => {
  data.roles = [{ ...customRole, permission_keys: keys }]
  const { screen } = await renderPage({ systemFeatures: { deployment_edition: 'ENTERPRISE' } })
  await expect
    .element(
      screen
        .getByRole('row', { name: /^Support/ })
        .getByRole('cell')
        .nth(3),
    )
    .toHaveTextContent(text)
})
