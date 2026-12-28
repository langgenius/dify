import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Role } from '@/models/access-control'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { MembersPage } from '../index'

const {
  membersRequest,
  rolesRequest,
  memberRolesRequest,
  updateRoles,
  inviteMember,
  removeMember,
  contactsEnabled,
} = vi.hoisted(() => ({
  membersRequest: vi.fn(),
  rolesRequest: vi.fn(),
  memberRolesRequest: vi.fn(),
  updateRoles: vi.fn(),
  inviteMember: vi.fn(),
  removeMember: vi.fn(),
  contactsEnabled: vi.fn(() => false),
}))
vi.mock('@/features/contacts/management/feature-flag', () => ({
  isContactsManagementEnabled: contactsEnabled,
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'features.get': async () =>
        (await import('@/test/console/features-fixture')).createFeaturesFixture({
          is_allow_transfer_workspace: true,
        }),
      'workspaces.byWorkspaceId.members.pendingInvitations.get': async () => ({ invitations: [] }),
      'workspaces.current.members.get': membersRequest,
      'workspaces.current.rbac.roles.get': rolesRequest,
      'workspaces.current.rbac.members.byMemberId.rbacRoles.get': memberRolesRequest,
      'workspaces.current.rbac.members.byMemberId.rbacRoles.put': updateRoles,
      'workspaces.current.members.inviteEmail.post': inviteMember,
      'workspaces.current.members.byMemberId.delete': removeMember,
    }),
  }
})
vi.mock('@/hooks/use-format-time-from-now', () => ({
  useFormatTimeFromNow: () => ({ formatTimeFromNow: (value: number) => `active:${value}` }),
}))

const createRole = (overrides: Partial<Role>): Role => ({
  id: 'role-1',
  tenant_id: 'tenant-1',
  type: 'workspace',
  category: 'global_custom',
  name: 'Role',
  description: '',
  is_builtin: false,
  permission_keys: [],
  role_tag: '',
  ...overrides,
})

const defaultAccounts: AccountWithRoleResponse[] = [
  {
    id: '1',
    name: 'Owner User',
    email: 'owner@example.com',
    avatar: '',
    avatar_url: '',
    role: 'owner',
    last_active_at: 1731000000,
    last_login_at: 1731000000,
    created_at: 1731000000,
    status: 'active',
    roles: [createRole({ id: 'owner-role', name: 'Owner', is_builtin: true, role_tag: 'owner' })],
  },
  {
    id: '2',
    name: 'Admin User',
    email: 'admin@example.com',
    avatar: '',
    avatar_url: '',
    role: 'admin',
    last_active_at: 1731000000,
    last_login_at: 1731000000,
    created_at: 1731000000,
    status: 'active',
    roles: [createRole({ id: 'admin-role', name: 'Admin', is_builtin: true })],
  },
]

let accounts: AccountWithRoleResponse[]
const choices = [
  createRole({ id: 'admin', name: 'Admin' }),
  createRole({ id: 'role-next', name: 'Next role' }),
  createRole({ id: 'role-extra', name: 'Extra role' }),
]
async function renderMembersPage(options: ConsoleQueryTestOptions = {}) {
  const { wrapper: UrlProvider, onUrlUpdate } = createNuqsTestWrapper()
  const page = (
    <UrlProvider>
      <MembersPage />
    </UrlProvider>
  )
  const view = renderWithConsoleQuery(page, {
    accountProfile: { id: '1', email: 'owner@example.com' },
    currentWorkspace: { name: 'Test Workspace', role: 'owner' },
    workspacePermissionKeys: ['workspace.member.manage'],
    features: { is_allow_transfer_workspace: true },
    systemFeatures: { is_email_setup: true },
    ...options,
  })
  await screen.findByRole('button', { name: 'Admin User' })
  return { ...view, onUrlUpdate }
}
const detailsDialog = () => screen.getByRole('dialog', { name: /members\.memberDetails\.title/ })
async function chooseRoles(user: ReturnType<typeof userEvent.setup>, multiple: boolean) {
  await user.click(screen.getByRole('button', { name: 'Admin User' }))
  const details = detailsDialog()
  await user.click(
    within(details).getByRole('button', {
      name: multiple ? /memberDetails\.assign(?=$|:)/ : 'common.operation.edit',
    }),
  )
  await user.click(await screen.findByRole('option', { name: /Next role/ }))
  if (multiple) await user.click(screen.getByRole('option', { name: /Extra role/ }))
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  return details
}

beforeEach(() => {
  vi.clearAllMocks()
  contactsEnabled.mockReturnValue(false)
  accounts = structuredClone(defaultAccounts)
  membersRequest.mockImplementation(async ({ query: { page, limit } }) => ({
    accounts: accounts.slice((page - 1) * limit, page * limit),
    total: accounts.length,
    pending_total: accounts.filter((account) => account.status === 'pending').length,
  }))
  removeMember.mockImplementation(async ({ params }: { params: { member_id: string } }) => {
    accounts = accounts.filter((account) => account.id !== params.member_id)
    return { result: 'success', tenant_id: 'tenant-1' }
  })
  rolesRequest.mockResolvedValue({
    data: choices,
    pagination: { current_page: 1, total_pages: 1, total_count: 3, per_page: 20 },
  })
  memberRolesRequest.mockResolvedValue({ roles: [] })
  updateRoles.mockImplementation(
    async ({ params, body }: { params: { member_id: string }; body: { role_ids: string[] } }) => {
      accounts = accounts.map((account) =>
        account.id === params.member_id
          ? { ...account, roles: choices.filter((role) => body.role_ids.includes(role.id)) }
          : account,
      )
      return { result: 'success' }
    },
  )
  inviteMember.mockResolvedValue({
    result: 'success',
    tenant_id: 'tenant-id',
    invitation_results: [
      { email: 'sent@example.com', status: 'success', url: 'http://invite/link' },
    ],
  })
})

async function openAdminRemoval(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: /members\.memberActions: Admin User/ }))
  await user.click(screen.getByRole('menuitem', { name: /members\.removeFromTeam$/ }))
  return screen.findByRole('alertdialog')
}

const contactOptionsKey = consoleQuery.workspaces.current.humanInput.v2.contactOptions.get.key({
  type: 'query',
})

describe('MembersPage removal', () => {
  async function setupActiveAdminRemoval(contactsGateEnabled: boolean) {
    contactsEnabled.mockReturnValue(contactsGateEnabled)
    accounts[1] = { ...accounts[1]!, status: 'active' }
    const user = userEvent.setup()
    // Contacts refresh through the invalidation fallback, as in the app.
    const { queryClient } = await renderMembersPage({
      queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }),
    })
    queryClient.setQueryData(contactOptionsKey, { cached: true })
    const dialog = await openAdminRemoval(user)
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    return { user, queryClient, dialog }
  }

  async function confirmAndVerifyRemoval(
    user: ReturnType<typeof userEvent.setup>,
    queryClient: ReturnType<typeof createConsoleQueryClient>,
    dialog: HTMLElement,
    buttonName: string,
  ) {
    await user.click(within(dialog).getByRole('button', { name: buttonName }))
    await waitFor(() =>
      expect(removeMember).toHaveBeenCalledExactlyOnceWith({ params: { member_id: '2' } }),
    )
    await waitFor(() =>
      expect(queryClient.getQueryState(contactOptionsKey)?.isInvalidated).toBe(true),
    )
  }

  it('uses the supported member endpoint with contact impact guidance when gate is enabled', async () => {
    const { user, queryClient, dialog } = await setupActiveAdminRemoval(true)
    expect(dialog).toHaveTextContent('contacts.memberRemoval.accessImpact')
    await confirmAndVerifyRemoval(user, queryClient, dialog, 'contacts.memberRemoval.remove')
  })

  it('uses the supported member endpoint without contact impact guidance when gate is disabled', async () => {
    const { user, queryClient, dialog } = await setupActiveAdminRemoval(false)
    expect(dialog).not.toHaveTextContent('contacts.memberRemoval.accessImpact')
    await confirmAndVerifyRemoval(user, queryClient, dialog, 'common.operation.confirm')
  })
})

describe('MembersPage', () => {
  it('loads the next page while keeping the workspace total', async () => {
    const user = userEvent.setup()
    accounts.push(
      ...Array.from({ length: 49 }, (_, i) => ({
        ...defaultAccounts[1]!,
        id: `extra-${i}`,
        name: `Member ${i}`,
        email: `extra${i}@example.com`,
      })),
    )
    await renderMembersPage()
    expect(screen.getByText('51')).toBeInTheDocument()
    expect(screen.queryByText('Member 48')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))
    expect(await screen.findByText('Member 48')).toBeInTheDocument()
    expect(screen.queryByText('Admin User')).not.toBeInTheDocument()
    expect(screen.getByText('51')).toBeInTheDocument()
    expect(membersRequest).toHaveBeenCalledWith({
      query: expect.objectContaining({ page: 2, limit: 50 }),
    })
  })

  it('keeps page 1 members visible with aria-busy while page 2 request is pending', async () => {
    const user = userEvent.setup()
    accounts.push(
      ...Array.from({ length: 49 }, (_, i) => ({
        ...defaultAccounts[1]!,
        id: `extra-${i}`,
        name: `Member ${i}`,
        email: `extra${i}@example.com`,
      })),
    )
    const page2Deferred = createDeferred<{
      accounts: AccountWithRoleResponse[]
      total: number
      pending_total: number
    }>()
    await renderMembersPage()
    expect(screen.getByText('owner@example.com')).toBeInTheDocument()

    membersRequest.mockReturnValueOnce(page2Deferred.promise)
    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))

    await waitFor(() =>
      expect(membersRequest).toHaveBeenCalledWith({
        query: expect.objectContaining({ page: 2, limit: 50 }),
      }),
    )

    // Transition keeps page 1 rows rendered in DOM while page 2 is still pending.
    expect(screen.getByText('owner@example.com')).toBeInTheDocument()
    const tbody = screen.getByRole('table').querySelector('tbody')
    expect(tbody).toHaveAttribute('aria-busy', 'true')
    expect(tbody).toHaveClass('opacity-60')

    await act(async () => {
      page2Deferred.resolve({
        accounts: accounts.slice(50),
        total: accounts.length,
        pending_total: 0,
      })
    })

    expect(await screen.findByText('Member 48')).toBeInTheDocument()
    expect(screen.queryByText('owner@example.com')).not.toBeInTheDocument()
    expect(screen.getByRole('table').querySelector('tbody')).not.toHaveAttribute('aria-busy')
  })

  it('shows account roles and the created time fallback in separate table cells', async () => {
    accounts[1] = { ...accounts[1]!, last_active_at: null, created_at: 1700000000 }
    await renderMembersPage()
    const row = screen.getByRole('row', { name: /admin@example.com/ })
    expect(within(row).getByRole('cell', { name: 'active:1700000000000' })).toBeInTheDocument()
    expect(within(row).getByRole('cell', { name: 'Admin' })).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Admin User' })).not.toHaveTextContent(
      'admin@example.com',
    )
  })

  it('sends an invitation and displays the returned invitation link without email delivery', async () => {
    const user = userEvent.setup()
    await renderMembersPage({ systemFeatures: { is_email_setup: false } })
    await user.click(screen.getByRole('button', { name: /members\.invite$/ }))
    await user.type(
      screen.getByRole('textbox', { name: /members\.emailRecipients/ }),
      'sent@example.com',
    )
    await user.click(screen.getByRole('combobox', { name: /members\.role/ }))
    await user.click(await screen.findByRole('option', { name: /Admin/ }))
    await user.click(screen.getByRole('button', { name: /members\.sendInvite/ }))
    expect(
      await screen.findByRole('dialog', { name: /members\.invitationSent$/ }),
    ).toBeInTheDocument()
    expect(inviteMember).toHaveBeenCalledOnce()
    expect(screen.getByRole('button', { name: 'http://invite/link' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /members\.ok$/ }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it.each([
    ['owner', 'owner@example.com', 'Owner User'],
    ['admin', 'admin@example.com', 'Admin User'],
  ] as const)(
    'does not allow assigning roles to the %s current member',
    async (role, email, name) => {
      const user = userEvent.setup()
      await renderMembersPage({ currentWorkspace: { role }, accountProfile: { email } })
      await user.click(screen.getByRole('button', { name }))
      const dialog = detailsDialog()
      expect(
        within(dialog).queryByRole('button', { name: 'common.operation.save' }),
      ).not.toBeInTheDocument()
      expect(
        within(dialog).queryByRole('button', { name: 'common.operation.edit' }),
      ).not.toBeInTheDocument()
      expect(updateRoles).not.toHaveBeenCalled()
    },
  )

  it('hides member management without permission while allowing member details', async () => {
    const user = userEvent.setup()
    await renderMembersPage({ currentWorkspace: { role: 'normal' }, workspacePermissionKeys: [] })
    expect(screen.queryByRole('button', { name: /members\.invite$/ })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /members\.memberActions(?=$|:)/ }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /account\.editWorkspaceInfo/ }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Admin User' }))
    expect(
      within(detailsDialog()).queryByRole('button', { name: 'common.operation.save' }),
    ).not.toBeInTheDocument()
  })

  it.each([false, true])(
    'saves selected roles and refreshes the member row with RBAC=%s',
    async (multiple) => {
      const user = userEvent.setup()
      await renderMembersPage({ systemFeatures: { is_email_setup: true, rbac_enabled: multiple } })
      const dialog = await chooseRoles(user, multiple)
      await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
      await waitFor(() =>
        expect(updateRoles).toHaveBeenCalledWith({
          params: { member_id: '2' },
          body: { role_ids: multiple ? ['role-next', 'role-extra'] : ['role-next'] },
        }),
      )
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(
        await within(screen.getByRole('row', { name: /admin@example.com/ })).findByText(
          'Next role',
        ),
      ).toBeInTheDocument()
    },
  )

  it('discards canceled role edits when reopening the shared details dialog', async () => {
    const user = userEvent.setup()
    await renderMembersPage()
    const dialog = await chooseRoles(user, false)
    expect(within(dialog).getByText('Next role')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Owner User' }))
    expect(within(detailsDialog()).getByText('owner@example.com')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Admin User' }))
    expect(within(detailsDialog()).getByText('admin@example.com')).toBeInTheDocument()
    expect(within(detailsDialog()).queryByText('Next role')).not.toBeInTheDocument()
    expect(updateRoles).not.toHaveBeenCalled()
  })

  it('keeps role edits while saving and after failure, then closes only after a successful retry', async () => {
    const user = userEvent.setup()
    let rejectSave!: (error: Error) => void
    updateRoles.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectSave = reject
        }),
    )
    await renderMembersPage()
    const dialog = await chooseRoles(user, false)
    const save = within(dialog).getByRole('button', { name: 'common.operation.save' })
    await user.click(save)
    await user.click(save)
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()
    expect(updateRoles).toHaveBeenCalledOnce()
    await act(async () => {
      rejectSave(
        createHttpError(new Response(null, { status: 400 }), {
          code: 'invalid_role',
          message: 'Server says why',
        }),
      )
    })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'requestErrors.code.invalid_role',
    )
    expect(within(dialog).getByText('Next role')).toBeInTheDocument()
    await user.click(save)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(updateRoles).toHaveBeenCalledTimes(2)
  })

  it('closes member details once a pending role save succeeds', async () => {
    const user = userEvent.setup()
    const save = updateRoles.getMockImplementation()!
    let resolveSave!: () => void
    updateRoles.mockImplementationOnce(async (input) => {
      await new Promise<void>((resolve) => {
        resolveSave = resolve
      })
      return save(input)
    })
    await renderMembersPage()
    const dialog = await chooseRoles(user, false)
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()
    await act(async () => {
      resolveSave()
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(
      await within(screen.getByRole('row', { name: /admin@example.com/ })).findByText('Next role'),
    ).toBeInTheDocument()
  })

  it('opens ownership transfer from the owner action without opening member details', async () => {
    const user = userEvent.setup()
    await renderMembersPage()
    await user.click(
      within(screen.getByRole('row', { name: /owner@example.com/ })).getByRole('button', {
        name: /members\.memberActions(?=$|:)/,
      }),
    )
    await user.click(screen.getByRole('menuitem', { name: /members\.transferOwnership$/ }))
    expect(
      await screen.findByRole('dialog', { name: /members\.transferModal\.title/ }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('dialog', { name: /members\.memberDetails\.title/ }),
    ).not.toBeInTheDocument()
  })

  it('discards canceled role selection and search before reopening from the member menu', async () => {
    const user = userEvent.setup()
    await renderMembersPage({ systemFeatures: { rbac_enabled: false } })
    const more = within(screen.getByRole('row', { name: /admin@example.com/ })).getByRole(
      'button',
      { name: /members\.memberActions/ },
    )
    const openRoles = async () => {
      await user.click(more)
      await user.click(screen.getByRole('menuitem', { name: /members\.editRole(?=$|:)/ }))
      const search = await screen.findByRole('combobox')
      await waitFor(() => expect(search).toHaveFocus())
      return search
    }
    const search = await openRoles()
    await user.click(await screen.findByRole('option', { name: /Next role/ }))
    await user.type(search, 'Next')
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await openRoles()).toHaveValue('')
    expect(await screen.findByRole('option', { name: /Next role/ })).toHaveAttribute(
      'aria-selected',
      'false',
    )
    expect(updateRoles).not.toHaveBeenCalled()
  })

  it('disables ownership transfer when the feature is unavailable', async () => {
    await renderMembersPage({ features: { is_allow_transfer_workspace: false } })
    expect(
      within(screen.getByRole('row', { name: /owner@example.com/ })).queryByRole('button', {
        name: /members\.memberActions(?=$|:)/,
      }),
    ).not.toBeInTheDocument()
  })

  it('discards a canceled workspace name edit before reopening', async () => {
    const user = userEvent.setup()
    await renderMembersPage()
    const edit = screen.getByRole('button', { name: /account\.editWorkspaceInfo/ })
    await user.click(edit)
    const input = screen.getByRole('textbox', { name: /account\.workspaceName$/ })
    await waitFor(() => expect(input).toHaveFocus())
    await user.clear(input)
    await user.type(input, 'Unsaved name')
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(edit)
    expect(screen.getByRole('textbox', { name: /account\.workspaceName$/ })).toHaveValue(
      'Test Workspace',
    )
  })

  it.each([
    ['sandbox', 5, 'plansCommon.member'],
    ['sandbox', 0, 'plansCommon.memberAfter'],
    ['team', 50, 'plansCommon.memberAfter'],
  ] as const)('shows the %s member allowance with limit %s', async (plan, limit, label) => {
    await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { billing: { subscription: { plan } }, members: { size: 2, limit } },
    })
    expect(screen.getByText(new RegExp(label))).toBeInTheDocument()
  })

  it('hands invitation results to a persistent dialog and closes them normally', async () => {
    const user = userEvent.setup()
    await renderMembersPage({ systemFeatures: { is_email_setup: false } })
    const invite = screen.getByRole('button', { name: /members\.invite$/ })
    await user.click(invite)
    await user.type(
      screen.getByRole('textbox', { name: /members\.emailRecipients/ }),
      'sent@example.com',
    )
    await user.click(screen.getByRole('combobox', { name: /members\.role$/ }))
    await user.click(await screen.findByRole('option', { name: /Admin/ }))
    await user.click(screen.getByRole('button', { name: /members\.sendInviteCount/ }))
    const results = await screen.findByRole('dialog', { name: /members\.invitationSent$/ })
    expect(results).toHaveTextContent('http://invite/link')
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: /members\.inviteTeamMember$/ }),
      ).not.toBeInTheDocument(),
    )
    await user.click(within(results).getByRole('button', { name: /members\.ok$/ }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(invite)
    expect(screen.getByRole('textbox', { name: /members\.emailRecipients/ })).toHaveValue('')
  })

  it('opens pricing directly when inviting on Cloud Sandbox at the plan limit', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      features: {
        billing: { subscription: { plan: 'sandbox' } },
        members: { size: 2, limit: 2 },
      },
    })
    await user.click(screen.getByRole('button', { name: /members\.invite$/ }))
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    expect(
      screen.queryByRole('dialog', { name: /members\.inviteTeamMember$/ }),
    ).not.toBeInTheDocument()
  })

  it('keeps invitation available at the displayed plan limit on paid Cloud plans', async () => {
    const user = userEvent.setup()
    await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      features: {
        billing: { subscription: { plan: 'professional' } },
        members: { size: 2, limit: 2 },
      },
    })
    await user.click(screen.getByRole('button', { name: /members\.invite$/ }))
    expect(screen.getByRole('dialog', { name: /members\.inviteTeamMember$/ })).toBeInTheDocument()
  })

  it('uses singular role column and opens pricing from the member menu on Cloud Sandbox when RBAC is enabled', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      features: {
        billing: { subscription: { plan: 'sandbox' } },
      },
    })

    expect(
      screen.getByRole('columnheader', { name: 'workspaceMembers.members.role' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('columnheader', { name: 'workspaceMembers.members.roles' }),
    ).not.toBeInTheDocument()

    await user.click(
      within(screen.getByRole('row', { name: /admin@example.com/ })).getByRole('button', {
        name: /members\.memberActions/,
      }),
    )
    await user.click(screen.getByRole('menuitem', { name: /members\.editRole(?=$|:)/ }))
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    expect(screen.queryByRole('dialog', { name: /members\.editRole/ })).not.toBeInTheDocument()
    expect(updateRoles).not.toHaveBeenCalled()
  })

  it('opens pricing from member details role edit on Cloud Sandbox when RBAC is enabled', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      features: {
        billing: { subscription: { plan: 'sandbox' } },
      },
    })

    await user.click(screen.getByRole('button', { name: 'Admin User' }))
    const details = detailsDialog()
    expect(
      within(details).queryByRole('button', { name: 'common.operation.save' }),
    ).not.toBeInTheDocument()
    await user.click(within(details).getByRole('button', { name: 'common.operation.edit' }))
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    expect(updateRoles).not.toHaveBeenCalled()
  })

  it('uses plural roles column on paid Cloud plans when RBAC management is enabled', async () => {
    await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      features: {
        billing: { subscription: { plan: 'professional' } },
      },
    })
    expect(
      screen.getByRole('columnheader', { name: 'workspaceMembers.members.roles' }),
    ).toBeInTheDocument()
  })

  it('renders a placeholder role column header in the skeleton while members are loading', async () => {
    const pendingMembers = createDeferred<{
      accounts: AccountWithRoleResponse[]
      total: number
      pending_total: number
    }>()
    membersRequest.mockReturnValueOnce(pendingMembers.promise)
    const { wrapper: UrlProvider } = createNuqsTestWrapper()
    renderWithConsoleQuery(
      <UrlProvider>
        <MembersPage />
      </UrlProvider>,
      {
        accountProfile: { id: '1', email: 'owner@example.com' },
        currentWorkspace: { name: 'Test Workspace', role: 'owner' },
        workspacePermissionKeys: ['workspace.member.manage'],
        features: { billing: { subscription: { plan: 'sandbox' } } },
        systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true, rbac_enabled: true },
      },
    )

    expect(
      screen.queryByRole('columnheader', { name: 'workspaceMembers.members.roles' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('columnheader', { name: 'workspaceMembers.members.role' }),
    ).not.toBeInTheDocument()

    await act(async () => {
      pendingMembers.resolve({
        accounts,
        total: accounts.length,
        pending_total: 0,
      })
    })
    expect(
      await screen.findByRole('columnheader', { name: 'workspaceMembers.members.role' }),
    ).toBeInTheDocument()
  })
})
