import type { AccessPolicy } from '@dify/contracts/api/console/workspaces/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { ACCOUNT_SETTING_TAB } from '../../constants'
import { createWorkspaceData, permissionSet, renderPage, workspaceApi } from './page-fixture'

let data: ReturnType<typeof createWorkspaceData>
const resourceTypes = ['app', 'dataset', 'agent'] as const
const fake = setupFakeApi(() => {
  const { rbac, ...current } = workspaceApi(() => data)
  const find = (policyId: string) =>
    resourceTypes.flatMap((type) => data.sets[type]).find(({ policy }) => policy.id === policyId)!
  const add = (policy: Omit<Partial<AccessPolicy>, 'id'>) => {
    const type = resourceTypes.find((item) => item === policy.resource_type)!
    const saved = permissionSet(type, { ...policy, index: 900 + data.sets[type].length })
    data.sets[type].push(saved)
    return saved.policy
  }
  return {
    console: {
      workspaces: {
        current: {
          ...current,
          rbac: {
            ...rbac,
            accessPolicies: {
              post: async ({ body }) => add(body),
              byPolicyId: {
                put: async ({ params, body }) => Object.assign(find(params.policy_id).policy, body),
                delete: async ({ params }) => {
                  for (const type of resourceTypes)
                    data.sets[type] = data.sets[type].filter(
                      ({ policy }) => policy.id !== params.policy_id,
                    )
                  return { result: 'success' }
                },
                copy: {
                  post: async ({ params }) => {
                    const { id: _id, ...policy } = find(params.policy_id).policy
                    return add({
                      ...policy,
                      name: `${policy.name} copy`,
                      is_builtin: false,
                      policy_key: 'copy',
                    })
                  },
                },
              },
            },
          },
        },
      },
    },
  }
})
const accessPolicies = () => fake.console.workspaces.current.rbac.accessPolicies
beforeEach(() => {
  data = createWorkspaceData()
  data.sets.app.push(
    permissionSet('app', { index: 50, name: 'Testers', permission_keys: ['app.acl.preview'] }),
  )
})
const renderSets = async () =>
  (
    await renderPage({
      tab: ACCOUNT_SETTING_TAB.PERMISSION_SET,
      systemFeatures: { deployment_edition: 'ENTERPRISE' },
    })
  ).screen

it('hides permission sets on Cloud and renders workspace roles directly', async () => {
  const { screen } = await renderPage({
    tab: ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS,
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
  })
  await expect.element(screen.getByRole('button', { name: 'Editor', exact: true })).toBeVisible()
  await expect
    .element(screen.getByRole('tab', { name: 'navigation.settings.permissionSet' }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('tab', { name: 'permission.role.tab' }))
    .not.toBeInTheDocument()
})

it.each(resourceTypes)('creates a permission set for the chosen %s resource', async (type) => {
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'permission.accessRule.newPermissionSet' }).click()
  await screen.getByRole('menuitem', { name: `permission.group.${type}` }).click()
  const sheet = screen.getByRole('dialog')
  await sheet
    .getByRole('textbox', { name: 'permission.permissionSet.nameLabel' })
    .fill('  Contractors  ')
  await sheet
    .getByRole('checkbox', { name: new RegExp(`^permissionKeys.${type}.acl.edit`) })
    .click()
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect
    .element(
      screen
        .getByRole('region', { name: `permission.group.${type}` })
        .getByRole('button', { name: 'Contractors', exact: true }),
    )
    .toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'permission.accessRule.newPermissionSet' }))
    .toHaveFocus()
  expect(accessPolicies().post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: {
        name: 'Contractors',
        description: '',
        resource_type: type,
        permission_keys: [`${type}.acl.edit`],
      },
    }),
  )
})

it('edits a custom permission set and shows a system one read-only', async () => {
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'app full', exact: true }).click()
  const system = screen.getByRole('dialog', { name: 'app full' })
  await expect.element(system.getByText(/permission.permissionSet.builtinHint/)).toBeVisible()
  await expect.element(system.getByRole('checkbox')).not.toBeInTheDocument()
  await system.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(system).not.toBeInTheDocument()

  await screen.getByRole('button', { name: 'Testers', exact: true }).click()
  const sheet = screen.getByRole('dialog', { name: 'Testers' })
  const save = sheet.getByRole('button', { name: 'common.operation.save' })
  await expect.element(save).toBeDisabled()
  await sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.edit/ }).click()
  await save.click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(accessPolicies().byPolicyId.put).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: expect.objectContaining({ permission_keys: ['app.acl.preview', 'app.acl.edit'] }),
    }),
  )
})

it('duplicates a system permission set in the language its name is shown in', async () => {
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'common.operation.moreActions app editing' }).click()
  await expect
    .element(screen.getByRole('menuitem', { name: 'common.operation.delete' }))
    .not.toBeInTheDocument()
  await screen.getByRole('menuitem', { name: 'permission.common.duplicateAction' }).click()
  await expect
    .element(screen.getByRole('button', { name: 'app editing copy', exact: true }))
    .toBeVisible()
  expect(accessPolicies().byPolicyId.copy.post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({ query: { language: 'en' } }),
  )
})

it('deletes a custom permission set and moves focus off its row', async () => {
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'common.operation.moreActions Testers' }).click()
  await screen.getByRole('menuitem', { name: 'common.operation.delete' }).click()
  await screen
    .getByRole('alertdialog')
    .getByRole('button', { name: 'common.operation.delete' })
    .click()
  await expect
    .element(screen.getByRole('button', { name: 'Testers', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'permission.accessRule.newPermissionSet' }))
    .toHaveFocus()
})

it('does not offer a workspace permission that a permission set cannot hold', async () => {
  data.sets.app.push(
    permissionSet('app', {
      index: 51,
      name: 'Exporters',
      permission_keys: [],
    }),
  )
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'Exporters', exact: true }).click()
  const sheet = screen.getByRole('dialog', { name: 'Exporters' })
  const logs = sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.log_and_annotation/ })
  await logs.click()
  await expect.element(logs).toBeChecked()
  await expect.element(sheet.getByText(/checklist.requires/)).not.toBeInTheDocument()
})

it('keeps the other resource types when one fails to load', async () => {
  fake.console.workspaces.current.rbac.workspace.apps.accessPolicy.get.mockRejectedValue(
    apiError({ status: 500, message: 'Unavailable' }),
  )
  const screen = await renderSets()
  const retry = screen
    .getByRole('region', { name: 'permission.group.app' })
    .getByRole('button', { name: 'common.operation.retry' })
  const datasetSet = screen.getByRole('button', { name: 'dataset full', exact: true })
  await expect.element(retry).toBeVisible()
  await expect.element(datasetSet).toBeVisible()

  const pending = hold(fake.console.workspaces.current.rbac.workspace.apps.accessPolicy.get)
  await retry.click()
  await pending.arrived
  await expect.element(retry).toHaveAttribute('aria-disabled', 'true')
  await expect.element(datasetSet).toBeVisible()
})

it('lists permission sets when the roles that use them fail to load', async () => {
  fake.console.workspaces.current.rbac.roles.get.mockRejectedValue(
    apiError({ status: 500, message: 'Unavailable' }),
  )
  const screen = await renderSets()
  await expect.element(screen.getByRole('button', { name: 'Testers', exact: true })).toBeVisible()
})

it('shows the resource types together once all of them have loaded', async () => {
  const pending = hold(fake.console.workspaces.current.rbac.workspace.agents.accessPolicy.get)
  const screen = await renderSets()
  await pending.arrived
  const appSet = screen.getByRole('button', { name: 'app full', exact: true })
  await expect.element(screen.getByRole('region', { name: 'permission.group.app' })).toBeVisible()
  await expect.element(appSet).not.toBeInTheDocument()
  pending.release()
  await expect.element(appSet).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'agent full', exact: true }))
    .toBeVisible()
})

it('does not hold back the other resource types while a failed one is tried again', async () => {
  fake.console.workspaces.current.rbac.workspace.apps.accessPolicy.get.mockRejectedValue(
    apiError({ status: 500, message: 'Unavailable' }),
  )
  const { screen } = await renderPage({
    tab: ACCOUNT_SETTING_TAB.PERMISSION_SET,
    systemFeatures: { deployment_edition: 'ENTERPRISE' },
    retry: true,
  })
  await expect
    .element(screen.getByRole('button', { name: 'dataset full', exact: true }))
    .toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.retry' }))
    .not.toBeInTheDocument()
})

it('duplicates two permission sets at once but not the same one twice', async () => {
  const copy = accessPolicies().byPolicyId.copy.post
  const pending = hold(copy)
  const screen = await renderSets()
  const duplicate = async (name: string) => {
    await screen.getByRole('button', { name: `common.operation.moreActions ${name}` }).click()
    await screen.getByRole('menuitem', { name: 'permission.common.duplicateAction' }).click()
    await expect.element(screen.getByRole('menu')).not.toBeInTheDocument()
  }
  await duplicate('app editing')
  await pending.arrived
  await duplicate('Testers')
  await duplicate('app editing')
  expect(copy).toHaveBeenCalledTimes(2)
  pending.release()
  await expect
    .element(screen.getByRole('button', { name: 'app editing copy', exact: true }))
    .toBeVisible()
})

it('asks before discarding a permission set draft', async () => {
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'Testers', exact: true }).click()
  const sheet = screen.getByRole('dialog', { name: 'Testers' })
  await sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.edit/ }).click()
  await userEvent.keyboard('{Enter}')
  await sheet.getByRole('button', { name: 'common.operation.cancel' }).click()
  await screen
    .getByRole('alertdialog', { name: 'permission.discard.title' })
    .getByRole('button', { name: 'permission.discard.confirm' })
    .click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(accessPolicies().byPolicyId.put).not.toHaveBeenCalled()
})

it('names the listed roles that use a permission set by default', async () => {
  data.sets.dataset[1]!.roles.push({
    binding_id: 'unlisted',
    role_id: 'unlisted',
    role_name: 'Unlisted',
  })
  const screen = await renderSets()
  const row = screen.getByRole('listitem').filter({ hasText: 'dataset editing' })
  await expect
    .element(row)
    .toMatchTextContent('permission.permissionSet.defaultFor:{"roles":"Editor"}')
})

it('shows the next permission set after one whose permissions failed to load', async () => {
  await page.viewport(1440, 900)
  onTestFinished(() => page.viewport(414, 896))
  fake.console.workspaces.current.rbac.rolePermissions.catalog.app.get.mockRejectedValue(
    apiError({ status: 500, message: 'Unavailable' }),
  )
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'app full', exact: true }).click()
  await expect
    .element(screen.getByRole('dialog').getByRole('button', { name: 'common.operation.retry' }))
    .toBeVisible()
  await screen
    .getByRole('button', { name: 'dataset full', exact: true })
    .click({ position: { x: 300, y: 12 } })
  const sheet = screen.getByRole('dialog', { name: 'dataset full' })
  await expect.element(sheet.getByText(/^permissionKeys.dataset.acl.edit/)).toBeVisible()
})

it('omits hidden permissions when starting a new permission set from an existing set', async () => {
  const baseAppCatalog = await workspaceApi(() => data).rbac.rolePermissions.catalog.app.get()
  fake.console.workspaces.current.rbac.rolePermissions.catalog.app.get.mockResolvedValue({
    groups: baseAppCatalog.groups.map((group) => ({
      ...group,
      permissions: [
        ...group.permissions,
        { key: 'app.acl.deploy', name: 'app.acl.deploy', description: '' },
      ],
    })),
  })
  data.sets.app[0]!.policy.permission_keys = ['app.acl.preview', 'app.acl.edit', 'app.acl.deploy']
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'permission.accessRule.newPermissionSet' }).click()
  await screen.getByRole('menuitem', { name: 'permission.group.app' }).click()
  const sheet = screen.getByRole('dialog')
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.preview/ }))
    .toBeVisible()
  await expect
    .element(sheet.getByRole('checkbox', { name: /^permissionKeys.app.acl.deploy/ }))
    .not.toBeInTheDocument()
  await sheet.getByRole('button', { name: 'permission.startFrom.permissionSet' }).click()
  await screen.getByRole('menuitem', { name: 'app full' }).click()
  await sheet
    .getByRole('textbox', { name: 'permission.permissionSet.nameLabel' })
    .fill('Visible Only')
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  expect(accessPolicies().post).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: {
        name: 'Visible Only',
        description: '',
        resource_type: 'app',
        permission_keys: ['app.acl.preview', 'app.acl.edit'],
      },
    }),
  )
})

it('scrolls to a new permission set that lands below the fold', async () => {
  data.sets.agent.push(
    ...Array.from({ length: 8 }, (_, index) =>
      permissionSet('agent', { index: 60 + index, name: `Agent set ${index}` }),
    ),
  )
  const screen = await renderSets()
  await screen.getByRole('button', { name: 'permission.accessRule.newPermissionSet' }).click()
  await screen.getByRole('menuitem', { name: 'permission.group.agent' }).click()
  const sheet = screen.getByRole('dialog')
  await sheet.getByRole('textbox', { name: 'permission.permissionSet.nameLabel' }).fill('Runners')
  await sheet.getByRole('button', { name: 'common.operation.create' }).click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Runners', exact: true }))
    .toBeInViewport()
})
