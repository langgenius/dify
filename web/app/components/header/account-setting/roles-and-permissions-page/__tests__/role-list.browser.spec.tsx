import { hold, setupFakeApi } from '@/test/fake-api'
import { roleListOptions } from '../queries'
import { createWorkspaceData, customRole, renderPage, workspaceApi } from './page-fixture'

let data: ReturnType<typeof createWorkspaceData>
const fake = setupFakeApi(() => ({
  console: { workspaces: { current: workspaceApi(() => data) } },
}))
beforeEach(() => {
  data = createWorkspaceData()
})

const support = (screen: Awaited<ReturnType<typeof renderPage>>['screen']) =>
  screen.getByRole('row', { name: /^Support/ })

it.each([
  { title: 'only create apps', keys: ['app.create_and_management'], text: '1/5' },
  { title: 'delete apps it cannot see', keys: ['app.acl.edit', 'app.acl.delete'], text: '2/5' },
])('counts the permissions of a role that can $title', async ({ keys, text }) => {
  data.roles = [{ ...customRole, permission_keys: keys }]
  const { screen } = await renderPage()
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toHaveTextContent(`permission.level.custom${text}`)
})

it('names what a role can do beyond its access level, starting with deleting', async () => {
  data.sets.app[0]!.policy.permission_keys = [
    'app.acl.preview',
    'app.acl.edit',
    'app.acl.monitor',
    'app.acl.delete',
    'app.acl.deploy',
  ]
  data.roles = [
    {
      ...customRole,
      permission_keys: ['app.acl.preview', 'app.acl.edit', 'app.acl.monitor', 'app.acl.delete'],
    },
  ]
  const { screen } = await renderPage()
  const access = support(screen).getByRole('cell').nth(0)
  await expect.element(access).toMatchTextContent('permission.level.edit')
  await expect.element(access).toMatchTextContent(/level\.extras.*app\.acl\.delete.*"total":2/)

  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  await expect
    .element(screen.getByRole('dialog').getByRole('button', { name: /^permission.group.app/ }))
    .toMatchTextContent('permission.level.edit')
})

it('names the only permission beyond an access level', async () => {
  data.roles = [
    { ...customRole, permission_keys: ['app.acl.preview', 'app.acl.edit', 'app.acl.delete'] },
  ]
  data.sets.app[0]!.policy.permission_keys = [
    'app.acl.preview',
    'app.acl.edit',
    'app.acl.delete',
    'app.acl.deploy',
  ]
  const { screen } = await renderPage()
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toMatchTextContent(/level\.extra:.*app\.acl\.delete/)
})

it('shows the same level in the sheet when a set grants more than the catalog lists', async () => {
  data.sets.app[0]!.policy.permission_keys!.push('app.acl.deploy')
  data.sets.app[0]!.roles = [
    { binding_id: customRole.id, role_id: customRole.id, role_name: customRole.name },
  ]
  const { screen } = await renderPage()
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toMatchTextContent('permission.level.full')
  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  await expect
    .element(screen.getByRole('dialog').getByRole('button', { name: /^permission.group.app/ }))
    .toMatchTextContent('permission.level.full')
})

it('says who can manage members and roles, and leaves other areas to the sheet', async () => {
  data.roles = [
    { ...customRole, permission_keys: ['workspace.role.manage', 'workspace.member.manage'] },
    { ...customRole, id: 'branding', name: 'Branding', permission_keys: ['customization.manage'] },
  ]
  const { screen } = await renderPage()
  await expect
    .element(support(screen))
    .toMatchTextContent(
      'role.manages:{"areas":"navigation.settings.members and permission.role.tab"}',
    )
  await expect
    .element(screen.getByRole('row', { name: /^Branding/ }).getByText(/role\.manages/))
    .not.toBeInTheDocument()
})

it('scrolls to a duplicate that lands below the fold', async () => {
  data.members = []
  data.roles.push(
    ...Array.from({ length: 12 }, (_, index) => ({
      ...customRole,
      id: `role-${index}`,
      name: `Role ${index}`,
    })),
  )
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'common.operation.moreActions Support' }).click()
  await screen.getByRole('menuitem', { name: 'permission.common.duplicateAction' }).click()
  await expect
    .element(screen.getByRole('button', { name: 'Support copy', exact: true }))
    .toBeInViewport()
})

it('scrolls to a new role once the sheet has closed', async () => {
  data.roles.push(
    ...Array.from({ length: 12 }, (_, index) => ({
      ...customRole,
      id: `role-${index}`,
      name: `Role ${index}`,
    })),
  )
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'permission.role.addRole' }).click()
  const sheet = screen.getByRole('dialog')
  await sheet.getByRole('textbox', { name: 'permission.role.modal.nameLabel' }).fill('Reviewer')
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Reviewer', exact: true }))
    .toBeInViewport()
})

it('does not question the gaps of the role that a new one starts from', async () => {
  data.roles[0]!.permission_keys = ['app.acl.edit']
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'permission.role.addRole' }).click()
  const sheet = screen.getByRole('dialog')
  await sheet.getByRole('button', { name: 'permission.startFrom.action' }).click()
  await screen.getByRole('menuitem', { name: 'Editor' }).click()
  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  const edit = sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.edit/ })
  await expect.element(edit).toBeChecked()
  await expect.element(sheet.getByText(/checklist.requires/)).not.toBeInTheDocument()
  await sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.delete/ }).click()
  await expect.element(sheet.getByText(/checklist.requires/)).toBeVisible()
})

it('leaves the draft alone when the role changes elsewhere', async () => {
  const { screen, queryClient } = await renderPage()
  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  const sheet = screen.getByRole('dialog')
  const save = sheet.getByRole('button', { name: 'common.operation.save' })
  await expect.element(save).toBeDisabled()
  data.roles = data.roles.map((role) =>
    role.id === customRole.id
      ? { ...role, name: 'Renamed', permission_keys: ['customization.manage'] }
      : role,
  )
  await queryClient.refetchQueries({ queryKey: roleListOptions('en').queryKey })
  await expect.element(screen.getByRole('dialog', { name: 'Renamed' })).toBeVisible()
  await expect.element(save).toBeDisabled()
  await expect.element(sheet.getByText(/permission.changes.count/)).not.toBeInTheDocument()
})

it('keeps another role open in a narrow window when an earlier duplicate is ready', async () => {
  data.members = []
  data.roles.splice(1, 0, { ...data.roles[0]!, id: customRole.tenant_id!, name: 'Viewer' })
  const pending = hold(fake.console.workspaces.current.rbac.roles.byRoleId.copy.post)
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'Editor', exact: true }).click()
  const editor = screen.getByRole('dialog', { name: 'Editor' })
  await editor.getByRole('button', { name: 'permission.common.duplicateAction' }).click()
  await pending.arrived
  await editor.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(editor).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Viewer', exact: true }).click()
  const viewer = screen.getByRole('dialog', { name: 'Viewer' })
  await expect.element(viewer).toBeVisible()
  pending.release()
  await expect.poll(() => data.roles.some(({ name }) => name === 'Editor copy')).toBe(true)
  await expect.element(screen.getByText('Editor copy', { exact: true })).toBeInTheDocument()
  await expect.element(viewer).toBeVisible()
})
