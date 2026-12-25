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
  const baseCatalog = await workspaceApi(() => data).rbac.rolePermissions.catalog.get()
  fake.console.workspaces.current.rbac.rolePermissions.catalog.get.mockResolvedValue({
    groups: baseCatalog.groups.map((group) =>
      group.group_key === 'app'
        ? {
            ...group,
            permissions: [
              ...group.permissions,
              { key: 'app.acl.access_config', name: 'app.acl.access_config', description: '' },
            ],
          }
        : group,
    ),
  })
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
  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'ENTERPRISE', enable_app_deploy: true },
  })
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
  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'ENTERPRISE', enable_app_deploy: true },
  })
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toMatchTextContent(/level\.extra:.*app\.acl\.delete/)
})

it('shows the same level in the sheet when a set grants more than the catalog lists', async () => {
  data.sets.app[0]!.policy.permission_keys!.push('app.acl.deploy')
  data.sets.app[0]!.roles = [
    { binding_id: customRole.id, role_id: customRole.id, role_name: customRole.name },
  ]
  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'ENTERPRISE', enable_app_deploy: true },
  })
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toMatchTextContent('permission.level.full')
  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  await expect
    .element(screen.getByRole('dialog').getByRole('button', { name: /^permission.group.app/ }))
    .toMatchTextContent('permission.level.full')
})

it('reaches full control on Cloud without hidden resource access-config permissions', async () => {
  data.sets.app[0]!.policy.permission_keys!.push('app.acl.access_config')
  data.roles = [
    {
      ...customRole,
      permission_keys: ['app.acl.preview', 'app.acl.edit', 'app.acl.delete'],
    },
  ]
  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true, enable_app_deploy: false },
  })
  await expect
    .element(support(screen).getByRole('cell').nth(0))
    .toHaveTextContent('permission.level.full')
  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  await expect
    .element(screen.getByRole('dialog').getByRole('button', { name: /^permission.group.app/ }))
    .toMatchTextContent('permission.level.full')
})

it('hides disabled feature permissions on Cloud while keeping App Library and saved hidden grants', async () => {
  const baseCatalog = await workspaceApi(() => data).rbac.rolePermissions.catalog.get()
  fake.console.workspaces.current.rbac.rolePermissions.catalog.get.mockResolvedValue({
    groups: [
      ...baseCatalog.groups.map((group) => {
        if (group.group_key === 'workspace') {
          return {
            ...group,
            permissions: [
              ...group.permissions,
              { key: 'channel.manage', name: 'channel.manage', description: '' },
            ],
          }
        }
        if (group.group_key === 'app') {
          return {
            ...group,
            permissions: [
              ...group.permissions,
              { key: 'app.acl.deploy', name: 'app.acl.deploy', description: '' },
              { key: 'app.acl.access_config', name: 'app.acl.access_config', description: '' },
              { key: 'app_library.access', name: 'app_library.access', description: '' },
            ],
          }
        }
        return group
      }),
      {
        group_key: 'skill',
        group_name: 'Skill',
        permissions: [{ key: 'skill.view', name: 'skill.view', description: '' }],
      },
    ],
  })
  data.roles = [
    {
      ...customRole,
      permission_keys: [
        'workspace.member.manage',
        'app.acl.preview',
        'skill.view',
        'channel.manage',
        'app.acl.access_config',
      ],
    },
  ]

  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true, enable_app_deploy: false },
    features: {
      billing: { subscription: { plan: 'professional' } },
      enable_skill: false,
      im_centrally_managed: true,
    },
  })
  await screen.getByRole('button', { name: 'Support', exact: true }).click()
  const sheet = screen.getByRole('dialog', { name: 'Support' })
  await expect
    .element(sheet.getByRole('button', { name: /^permission.group.skill/ }))
    .not.toBeInTheDocument()

  await sheet.getByRole('button', { name: /^permission.group.app/ }).click()
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.app_library.access/ }))
    .toBeVisible()
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.deploy/ }))
    .not.toBeInTheDocument()
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.access_config/ }))
    .not.toBeInTheDocument()
  await sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.preview/ }).click()
  await expect.element(sheet.getByText(/checklist.requires/)).not.toBeInTheDocument()

  await sheet.getByRole('button', { name: /^permission.group.workspace/ }).click()
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.channel.manage/ }))
    .not.toBeInTheDocument()
  await sheet.getByRole('checkbox', { name: /^permissionKeys.workspace.member.manage/ }).click()
  await sheet.getByRole('button', { name: 'common.operation.save' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.rbac.roles.byRoleId.put).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { role_id: customRole.id },
      body: {
        name: 'Support',
        description: 'Answers customers',
        permission_keys: ['skill.view', 'channel.manage', 'app.acl.access_config'],
      },
    }),
  )
})

it('omits hidden permissions when starting a new role from an existing role', async () => {
  data.roles = [
    {
      ...data.roles[0]!,
      permission_keys: [
        'app.acl.preview',
        'app.acl.access_config',
        'app.acl.deploy',
        'skill.view',
        'channel.manage',
      ],
    },
  ]
  data.sets.dataset[1]!.policy.permission_keys = ['dataset.acl.edit', 'dataset.acl.access_config']

  const { screen } = await renderPage({
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true, enable_app_deploy: false },
    features: {
      billing: { subscription: { plan: 'professional' } },
      enable_skill: false,
      im_centrally_managed: true,
    },
  })
  await screen.getByRole('button', { name: 'permission.role.addRole' }).click()
  const sheet = screen.getByRole('dialog', { name: 'permission.role.modal.create.title' })
  await sheet.getByRole('button', { name: 'permission.startFrom.role' }).click()
  await screen.getByRole('menuitem', { name: 'Editor' }).click()
  await sheet.getByRole('textbox', { name: 'permission.role.modal.nameLabel' }).fill('Cloud Copy')
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.rbac.roles.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: {
        name: 'Cloud Copy',
        description: '',
        permission_keys: ['app.acl.preview', 'dataset.acl.edit', 'dataset.acl.preview'],
      },
    }),
  )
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
  await sheet.getByRole('button', { name: 'permission.startFrom.role' }).click()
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
  await expect.element(editor).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Viewer', exact: true }).click()
  const viewer = screen.getByRole('dialog', { name: 'Viewer' })
  await expect.element(viewer).toBeVisible()
  pending.release()
  await expect.poll(() => data.roles.some(({ name }) => name === 'Editor copy')).toBe(true)
  await expect.element(screen.getByText('Editor copy', { exact: true })).toBeInTheDocument()
  await expect.element(viewer).toBeVisible()
})
