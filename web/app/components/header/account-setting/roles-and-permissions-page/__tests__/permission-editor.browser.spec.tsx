import { userEvent } from 'vite-plus/test/browser'
import { setupFakeApi } from '@/test/fake-api'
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
