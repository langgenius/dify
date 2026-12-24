import { page, userEvent } from 'vite-plus/test/browser'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createWorkspaceData, customRole, renderPage, workspaceApi } from './page-fixture'

let data: ReturnType<typeof createWorkspaceData>
const fake = setupFakeApi(() => ({
  console: { workspaces: { current: workspaceApi(() => data) } },
}))
const roles = () => fake.console.workspaces.current.rbac.roles
beforeEach(() => {
  data = createWorkspaceData()
})

const permission = (key: string) => ({ name: new RegExp(`^permissionKeys.${key}`) })
type Screen = Awaited<ReturnType<typeof renderPage>>['screen']
const openRole = async (screen: Screen, name: string) => {
  await screen.getByRole('button', { name, exact: true }).click()
  return screen.getByRole('dialog', { name })
}
const openMenu = async (screen: Screen, name: string, action: string) => {
  await screen.getByRole('button', { name: `common.operation.moreActions ${name}` }).click()
  await screen.getByRole('menuitem', { name: action }).click()
}

// spec: workspace-rbac/ee-role-review-includes-access-granted-through-default-permission-sets
it('shows the access a role has through its own permissions and its default permission sets', async () => {
  const { screen } = await renderPage()
  const editor = screen.getByRole('row', { name: /^Editor/ })
  await expect.element(editor.getByRole('cell').nth(0)).toHaveTextContent('permission.level.full')
  await expect.element(editor.getByRole('cell').nth(1)).toHaveTextContent('permission.level.edit')
  await expect.element(editor.getByRole('cell').nth(2)).toHaveTextContent('permission.level.none')
  await expect
    .element(
      screen
        .getByRole('row', { name: /^Support/ })
        .getByRole('cell')
        .nth(3),
    )
    .toHaveTextContent('2')

  const sheet = await openRole(screen, 'Editor')
  await expect.element(sheet.getByText(/permission.role.builtinHint/)).toBeVisible()
  await sheet.getByRole('button', { name: /^permission.group.dataset/ }).click()
  await expect
    .element(sheet.getByRole('listitem').filter({ hasText: 'permissionKeys.dataset.acl.edit' }))
    .toBeVisible()
  await expect
    .element(sheet.getByRole('img', { name: 'permission.checklist.granted' }))
    .toHaveLength(2)
  await expect.element(sheet.getByRole('checkbox')).not.toBeInTheDocument()
  await expect
    .element(sheet.getByRole('button', { name: 'common.operation.save' }))
    .not.toBeInTheDocument()
})

it('creates a role and keeps the draft when saving fails', async () => {
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'permission.role.addRole' }).click()
  const sheet = screen.getByRole('dialog', { name: 'permission.role.modal.create.title' })
  const name = sheet.getByRole('textbox', { name: 'permission.role.modal.nameLabel' })
  await expect.element(name).toHaveFocus()
  const create = sheet.getByRole('button', { name: 'common.operation.create' })
  await create.click()
  await expect.element(sheet.getByText('permission.fields.nameRequired')).toBeVisible()
  expect(roles().post).not.toHaveBeenCalled()

  await name.fill('  Reviewer  ')
  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  await sheet.getByRole('checkbox', permission('app.acl.edit')).click()
  await sheet.getByRole('button', { name: 'permission.checklist.grantRequired' }).click()
  await expect.element(sheet.getByRole('checkbox', permission('app.acl.preview'))).toBeChecked()
  const pending = hold(roles().post)
  await create.click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(sheet).toBeVisible()
  pending.reject(apiError({ status: 409, message: 'Name taken' }))
  await expect.element(sheet.getByRole('alert')).toBeVisible()
  await expect.element(name).toHaveValue('  Reviewer  ')
  await sheet.getByRole('checkbox', permission('app.acl.preview')).click()
  await sheet.getByRole('button', { name: 'permission.checklist.grantRequired' }).click()

  await create.click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Reviewer', exact: true })).toBeVisible()
  expect(roles().post).toHaveBeenLastCalledWith(
    expect.objectContaining({
      body: {
        name: 'Reviewer',
        description: '',
        permission_keys: ['app.acl.edit', 'app.acl.preview'],
      },
    }),
  )
})

it('filters permissions without submitting the draft', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await sheet.getByRole('checkbox', permission('workspace.member.manage')).click()
  const search = sheet.getByRole('searchbox', { name: 'permission.permissionList.search' })
  await search.fill('dataset.acl.edit')
  await userEvent.keyboard('{Enter}')
  await expect.element(sheet.getByRole('checkbox', permission('dataset.acl.edit'))).toBeVisible()
  await expect
    .element(sheet.getByRole('checkbox', permission('workspace.member.manage')))
    .not.toBeInTheDocument()
  await sheet.getByRole('checkbox', permission('dataset.acl.edit')).click()
  await sheet.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(roles().byRoleId.put).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: expect.objectContaining({ permission_keys: ['dataset.acl.edit'] }),
    }),
  )
})

it('starts a role from everything another role can do', async () => {
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'permission.role.addRole' }).click()
  const sheet = screen.getByRole('dialog', { name: 'permission.role.modal.create.title' })
  await sheet.getByRole('button', { name: 'permission.startFrom.role' }).click()
  await screen.getByRole('menuitem', { name: 'Support' }).click()
  await sheet.getByRole('button', { name: 'permission.startFrom.role' }).click()
  await screen.getByRole('menuitem', { name: 'Editor' }).click()
  await sheet.getByRole('textbox', { name: 'permission.role.modal.nameLabel' }).fill('Writer')
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(roles().post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: expect.objectContaining({
        permission_keys: [
          'app.acl.preview',
          'app.acl.edit',
          'app.acl.delete',
          'dataset.acl.edit',
          'dataset.acl.preview',
        ],
      }),
    }),
  )
})

it('asks before discarding a draft and starts the next session from the saved role', async () => {
  const { screen } = await renderPage()
  let sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await sheet.getByRole('checkbox', permission('workspace.member.manage')).click()
  await expect.element(sheet.getByText(/permission.changes.affectedMembers:.*2/)).toBeVisible()

  await userEvent.keyboard('{Escape}')
  const confirm = screen.getByRole('alertdialog', { name: 'permission.discard.title' })
  await confirm.getByRole('button', { name: 'permission.discard.keepEditing' }).click()
  await expect.element(confirm).not.toBeInTheDocument()
  await expect
    .element(sheet.getByRole('checkbox', permission('workspace.member.manage')))
    .not.toBeChecked()

  await sheet.getByRole('button', { name: 'common.operation.cancel' }).click()
  await confirm.getByRole('button', { name: 'permission.discard.confirm' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Support', exact: true })).toHaveFocus()

  sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await expect
    .element(sheet.getByRole('checkbox', permission('workspace.member.manage')))
    .toBeChecked()
  await userEvent.keyboard('{Escape}')
  await expect.element(sheet).not.toBeInTheDocument()
  expect(roles().byRoleId.put).not.toHaveBeenCalled()
})

it('shows the summary of an area only while the area is closed', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  const area = sheet.getByRole('button', { name: /^permission.group.workspace/ })
  const summary = area.getByText(/permissionKeys.workspace.member.manage/)
  await expect.element(summary).toBeVisible()
  await expect.element(area).toHaveAccessibleName(/workspace.member.manage/)

  await area.click()
  await expect
    .element(sheet.getByRole('checkbox', permission('workspace.member.manage')))
    .toBeVisible()
  await expect.element(summary).not.toBeVisible()
  await expect.element(area).not.toHaveAccessibleName(/workspace.member.manage/)
})

it('names a needed permission without moving the list, and grants it on request', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  const area = sheet.getByRole('button', { name: /^permission.group.app/ })
  await area.click()
  const edit = sheet.getByRole('checkbox', permission('app.acl.edit'))
  await expect.element(edit).toBeVisible()
  const distance = () =>
    edit.element().getBoundingClientRect().top - area.element().getBoundingClientRect().top
  const before = distance()
  await edit.click()
  const grant = sheet.getByRole('button', { name: 'permission.checklist.grantRequired' })
  await expect.element(grant).toBeVisible()
  expect(distance()).toBe(before)

  const search = sheet.getByRole('searchbox', { name: 'permission.permissionList.search' })
  await search.fill('app.acl.delete')
  await expect.element(edit).not.toBeInTheDocument()
  await expect.element(grant).toBeVisible()
  await search.clear()

  await grant.click()
  await expect.element(sheet.getByRole('checkbox', permission('app.acl.preview'))).toBeChecked()
  await expect.element(grant).not.toBeInTheDocument()
  await expect.element(sheet.getByRole('status')).toHaveFocus()
})

it('keeps the needed permission in sight while the list is scrolled', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  await sheet.getByRole('button', { name: /^permission.group.dataset/ }).click()
  await sheet.getByRole('checkbox', permission('app.acl.edit')).click()
  await sheet.getByRole('checkbox', permission('dataset.acl.delete')).click()
  const hint = sheet.getByRole('status')
  await expect.element(hint).toBeInViewport()
  await expect.element(hint).toMatchTextContent(/requires:.*dataset\.acl\.preview/)

  await sheet.getByRole('button', { name: 'permission.checklist.grantRequired' }).click()
  await expect.element(hint).toMatchTextContent(/requires:.*app\.acl\.preview/)
})

it('leaves granting role management to its own checkbox', async () => {
  data.roles = [{ ...customRole, permission_keys: [] }]
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await sheet.getByRole('checkbox', permission('workspace.member.manage')).click()
  await expect
    .element(sheet.getByText(/permission.checklist.requires:.*workspace.role.manage/))
    .toBeVisible()
  await expect
    .element(sheet.getByRole('button', { name: 'permission.checklist.grantRequired' }))
    .not.toBeInTheDocument()
})

it('does not save the draft when Enter is pressed on a checkbox', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  await sheet.getByRole('checkbox', permission('app.acl.edit')).click()
  await userEvent.keyboard('{Enter}')
  await sheet.getByRole('button', { name: /^permission.group.dataset/ }).click()
  await sheet.getByRole('button', { name: /^permission.group.agent/ }).click()
  await expect.element(sheet).toBeVisible()
  expect(roles().byRoleId.put).not.toHaveBeenCalled()
})

it('keeps open areas while the members are looked at', async () => {
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await sheet.getByRole('tab', { name: /permission.role.columns.members/ }).click()
  await expect.element(sheet.getByText('alice@example.com')).toBeVisible()
  await sheet.getByRole('tab', { name: 'permission.permissionSet.permissions' }).click()
  await expect
    .element(sheet.getByRole('checkbox', permission('workspace.member.manage')))
    .toBeVisible()
})

it('makes way for the list when a system role is duplicated in a narrow window', async () => {
  data.members[0]!.roles!.push({ id: data.roles[0]!.id, name: 'Editor' })
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Editor')
  await sheet.getByRole('button', { name: 'permission.common.duplicateAction' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  const dialog = screen.getByRole('alertdialog')
  await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true)
  await dialog.getByRole('button', { name: 'permission.role.copyPermissionsOnly' }).click()
  await expect
    .element(screen.getByRole('button', { name: 'Editor copy', exact: true }))
    .toBeInViewport()
})

it('keeps IP policy grants that Enterprise does not show when saving a role', async () => {
  data.roles = [{ ...customRole, permission_keys: ['workspace.member.manage', 'ip_policy.view'] }]
  const { screen } = await renderPage({ systemFeatures: { deployment_edition: 'ENTERPRISE' } })
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await expect
    .element(sheet.getByRole('checkbox', permission('ip_policy.view')))
    .not.toBeInTheDocument()
  await sheet.getByRole('checkbox', permission('workspace.member.manage')).click()
  await sheet.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(roles().byRoleId.put).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { role_id: customRole.id },
      body: {
        name: 'Support',
        description: 'Answers customers',
        permission_keys: ['ip_policy.view'],
      },
    }),
  )
})

it.each([
  { action: 'permission.role.copyPermissionsOnly', copyMembers: false },
  { action: 'permission.role.copyWithMembers', copyMembers: true },
])('duplicates a role with $action', async ({ action, copyMembers }) => {
  const { screen } = await renderPage()
  await openMenu(screen, 'Support', 'permission.common.duplicateAction')
  const dialog = screen.getByRole('alertdialog')
  await expect
    .element(dialog)
    .toMatchTextContent('permission.role.copyMembersDescription:{"name":"Support","count":2}')
  await dialog.getByRole('button', { name: action }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Support copy', exact: true }))
    .toBeVisible()
  expect(roles().byRoleId.copy.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { role_id: customRole.id },
      body: { copy_member: copyMembers },
    }),
  )
})

it('asks without a member count while the members load', async () => {
  const pending = hold(fake.console.workspaces.current.members.get)
  const { screen } = await renderPage()
  await openMenu(screen, 'Support', 'permission.common.duplicateAction')
  const dialog = screen.getByRole('alertdialog')
  await expect.element(dialog).toBeVisible()
  await expect
    .element(dialog.getByText(/permission.role.copyMembersDescription/))
    .not.toBeInTheDocument()
  pending.release()
  await expect
    .element(dialog)
    .toMatchTextContent('permission.role.copyMembersDescription:{"name":"Support","count":2}')
})

it('duplicates a role without members at once', async () => {
  data.members = []
  const pending = hold(roles().byRoleId.copy.post)
  const { screen } = await renderPage()
  await expect
    .element(
      screen
        .getByRole('row', { name: /^Support/ })
        .getByRole('cell')
        .nth(3),
    )
    .toHaveTextContent('0')
  await openMenu(screen, 'Support', 'permission.common.duplicateAction')
  await pending.arrived
  await openMenu(screen, 'Support', 'permission.common.duplicateAction')
  pending.release()
  await expect
    .element(screen.getByRole('button', { name: 'Support copy', exact: true }))
    .toBeVisible()
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  expect(roles().byRoleId.copy.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ body: { copy_member: false } }),
  )
})

it('keeps a failed deletion open for retry and then moves focus off the deleted row', async () => {
  const { screen } = await renderPage()
  await openMenu(screen, 'Support', 'common.operation.delete')
  const dialog = screen.getByRole('alertdialog')
  const confirm = dialog.getByRole('button', { name: 'common.operation.delete' })
  const pending = hold(roles().byRoleId.delete)
  await confirm.click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Delete failed' }))
  await expect.element(dialog.getByRole('alert')).toBeVisible()

  await confirm.click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Support', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'permission.role.addRole' }))
    .toHaveFocus()
})

it('recovers from a failed role list', async () => {
  roles().get.mockRejectedValue(apiError({ status: 500, message: 'Unavailable' }))
  const { screen } = await renderPage()
  const retry = screen.getByRole('button', { name: 'common.operation.retry' })
  await expect.element(retry).toBeVisible()
  roles().get.mockImplementation(workspaceApi(() => data).rbac.roles.get)
  await retry.click()
  await expect.element(screen.getByRole('button', { name: 'Support', exact: true })).toBeVisible()
})

it('does not state a member count it could not load', async () => {
  fake.console.workspaces.current.members.get.mockRejectedValue(
    apiError({ status: 500, message: 'Unavailable' }),
  )
  const { screen } = await renderPage()
  await openMenu(screen, 'Support', 'permission.common.duplicateAction')
  const dialog = screen.getByRole('alertdialog')
  await expect
    .element(
      dialog.getByRole('heading', { name: 'permission.role.duplicateTitle:{"name":"Support"}' }),
    )
    .toBeVisible()
  await expect
    .element(dialog.getByText(/permission.role.copyMembersDescription/))
    .not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(roles().byRoleId.copy.post).not.toHaveBeenCalled()

  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await sheet.getByRole('checkbox', permission('workspace.member.manage')).click()
  await expect.element(sheet.getByText(/permission.changes.count/)).toBeVisible()
  await expect
    .element(sheet.getByText(/permission.changes.affectedMembers/))
    .not.toBeInTheDocument()
  await sheet.getByRole('tab', { name: /permission.role.columns.members/ }).click()
  await expect.element(sheet.getByRole('button', { name: 'common.operation.retry' })).toBeVisible()
})

it('toggles a group at once and keeps what a default permission set grants', async () => {
  const roles = [{ binding_id: customRole.id, role_id: customRole.id, role_name: customRole.name }]
  data.sets.app[1]!.roles = roles
  data.sets.app[2]!.policy.permission_keys = ['app.acl.preview', 'app.acl.monitor']
  data.sets.app[1]!.policy.permission_keys = ['app.acl.preview', 'app.acl.edit']
  const { screen } = await renderPage()
  const sheet = await openRole(screen, 'Support')
  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  const group = sheet.getByRole('checkbox', { name: 'permission.level.view' })
  const preview = sheet.getByRole('checkbox', permission('app.acl.preview'))
  const monitor = sheet.getByRole('checkbox', permission('app.acl.monitor'))
  await expect.element(preview).toBeChecked()
  await expect.element(preview).toHaveAttribute('aria-disabled', 'true')
  await expect.element(group).toHaveAttribute('aria-checked', 'mixed')

  await group.click()
  await expect.element(monitor).toBeChecked()
  await group.click()
  await expect.element(monitor).not.toBeChecked()
  await expect.element(preview).toBeChecked()
  await group.click()
  await expect.element(monitor).toBeChecked()
  await sheet.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.rbac.roles.byRoleId.put).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: expect.objectContaining({
        permission_keys: ['workspace.member.manage', 'app.acl.monitor'],
      }),
    }),
  )
})

it('leaves the role that is shown by then open when a duplicate is ready', async () => {
  await page.viewport(1440, 900)
  onTestFinished(() => page.viewport(414, 896))
  data.members = []
  data.roles.splice(1, 0, { ...data.roles[0]!, id: customRole.tenant_id!, name: 'Viewer' })
  const pending = hold(roles().byRoleId.copy.post)
  const { screen } = await renderPage()
  const editor = await openRole(screen, 'Editor')
  await editor.getByRole('button', { name: 'permission.common.duplicateAction' }).click()
  await pending.arrived
  await screen
    .getByRole('button', { name: 'Viewer', exact: true })
    .click({ position: { x: 300, y: 12 } })
  const viewer = screen.getByRole('dialog', { name: 'Viewer' })
  await expect.element(viewer).toBeVisible()
  pending.release()
  await expect
    .element(screen.getByRole('button', { name: 'Editor copy', exact: true }))
    .toBeVisible()
  await expect.element(viewer).toBeVisible()
})

it('keeps the list usable beside a system role and hands over to the editor', async () => {
  await page.viewport(1440, 900)
  onTestFinished(() => page.viewport(414, 896))
  data.roles.splice(1, 0, { ...data.roles[0]!, id: customRole.tenant_id!, name: 'Viewer' })
  const { screen } = await renderPage()
  await screen.getByRole('button', { name: 'Editor', exact: true }).click()
  await expect.element(screen.getByRole('dialog', { name: 'Editor' })).toBeVisible()
  await screen
    .getByRole('button', { name: 'Viewer', exact: true })
    .click({ position: { x: 300, y: 12 } })
  await expect.element(screen.getByRole('dialog', { name: 'Viewer' })).toBeVisible()
  await expect.element(screen.getByRole('dialog', { name: 'Editor' })).not.toBeInTheDocument()

  await screen
    .getByRole('button', { name: 'Support', exact: true })
    .click({ position: { x: 300, y: 12 } })
  const editor = screen.getByRole('dialog', { name: 'Support' })
  await expect.element(editor).toBeVisible()
  await expect.element(screen.getByRole('dialog', { name: 'Viewer' })).not.toBeInTheDocument()
  await expect.poll(() => editor.element().contains(document.activeElement)).toBe(true)
})
