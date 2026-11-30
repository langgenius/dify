import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Role } from '@/models/access-control'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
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
      'workspaces.current.members.paginated.get': membersRequest,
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
  const page = (
    <NuqsTestingAdapter>
      <MembersPage />
    </NuqsTestingAdapter>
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
  return view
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
  membersRequest.mockImplementation(
    async (input?: { query?: { page?: number; limit?: number; keyword?: string } }) => {
      const page = input?.query?.page ?? 1
      const limit = input?.query?.limit ?? 20
      const keyword = input?.query?.keyword?.trim().toLowerCase()
      const filtered = keyword
        ? accounts.filter(
            (account) =>
              account.name.toLowerCase().includes(keyword) ||
              account.email.toLowerCase().includes(keyword),
          )
        : accounts
      const start = (page - 1) * limit
      const data = filtered.slice(start, start + limit)
      return {
        data,
        total: filtered.length,
        workspace_total: accounts.length,
        workspace_pending: accounts.filter((account) => account.status === 'pending').length,
        page,
        limit,
        has_more: start + data.length < filtered.length,
      }
    },
  )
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
  it.each([
    { status: 'active', enabled: true, contactCopy: true },
    { status: 'active', enabled: false, contactCopy: false },
  ])(
    'uses the supported member endpoint for status=$status and gate=$enabled',
    async ({ status, enabled, contactCopy }) => {
      contactsEnabled.mockReturnValue(enabled)
      accounts[1] = { ...accounts[1]!, status }
      const user = userEvent.setup()
      // Contacts refresh through the invalidation fallback, as in the app.
      const { queryClient } = await renderMembersPage({
        queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }),
      })
      queryClient.setQueryData(contactOptionsKey, { cached: true })
      const dialog = await openAdminRemoval(user)
      expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
      if (contactCopy) expect(dialog).toHaveTextContent('contacts.memberRemoval.accessImpact')
      await user.click(
        within(dialog).getByRole('button', {
          name: contactCopy ? 'contacts.memberRemoval.remove' : 'common.operation.confirm',
        }),
      )
      await waitFor(() =>
        expect(removeMember).toHaveBeenCalledExactlyOnceWith({ params: { member_id: '2' } }),
      )
      await waitFor(() =>
        expect(queryClient.getQueryState(contactOptionsKey)?.isInvalidated).toBe(true),
      )
    },
  )
})

describe('MembersPage', () => {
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

  it('keeps invitation available at the displayed plan limit', async () => {
    const user = userEvent.setup()
    await renderMembersPage({
      systemFeatures: { deployment_edition: 'CLOUD', is_email_setup: true },
      features: { billing: { subscription: { plan: 'sandbox' } }, members: { size: 2, limit: 2 } },
    })
    await user.click(screen.getByRole('button', { name: /members\.invite$/ }))
    expect(screen.getByRole('dialog', { name: /members\.inviteTeamMember$/ })).toBeInTheDocument()
  })

  it('searches members on the server and shows empty state without losing header counts', async () => {
    const user = userEvent.setup()
    await renderMembersPage()

    const search = screen.getByPlaceholderText('common.placeholder.search')
    await user.type(search, 'admin@')

    await waitFor(() =>
      expect(membersRequest).toHaveBeenCalledWith(
        expect.objectContaining({
          query: expect.objectContaining({
            page: 1,
            limit: 20,
            include_roles: true,
            keyword: 'admin@',
          }),
        }),
      ),
    )
    expect(screen.getByRole('row', { name: /admin@example\.com/ })).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByRole('row', { name: /owner@example\.com/ })).not.toBeInTheDocument(),
    )
    // Header count still reflects total unfiltered workspace members (2).
    expect(screen.getByText('2')).toBeInTheDocument()

    await user.clear(search)
    await user.type(search, 'nobody@example.com')
    expect(await screen.findByText('common.noData')).toBeInTheDocument()
  })

  it('paginates workspace members and resets to page 1 when searching', async () => {
    const user = userEvent.setup()
    accounts = [
      ...structuredClone(defaultAccounts),
      ...Array.from({ length: 19 }, (_, index) => ({
        id: String(index + 3),
        name: `Member ${index + 3}`,
        email: `member${index + 3}@example.com`,
        avatar: '',
        avatar_url: '',
        role: 'normal',
        last_active_at: 1731000000,
        last_login_at: 1731000000,
        created_at: 1731000000,
        status: 'active',
        roles: [],
      })),
    ]

    await renderMembersPage()

    expect(screen.getByRole('button', { name: 'Member 20' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Member 21' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))
    expect(await screen.findByRole('button', { name: 'Member 21' })).toBeInTheDocument()
    expect(membersRequest).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({
          page: 2,
          limit: 20,
          include_roles: true,
        }),
      }),
    )

    const search = screen.getByPlaceholderText('common.placeholder.search')
    await user.type(search, 'Member 21')
    await waitFor(() =>
      expect(membersRequest).toHaveBeenCalledWith(
        expect.objectContaining({
          query: expect.objectContaining({
            page: 1,
            limit: 20,
            include_roles: true,
            keyword: 'Member 21',
          }),
        }),
      ),
    )
    expect(screen.getByRole('button', { name: 'Member 21' })).toBeInTheDocument()
  })

  it('shows an error alert and recovers on retry when loading another page fails', async () => {
    const user = userEvent.setup()
    accounts = [
      ...structuredClone(defaultAccounts),
      ...Array.from({ length: 19 }, (_, index) => ({
        id: String(index + 3),
        name: `Member ${index + 3}`,
        email: `member${index + 3}@example.com`,
        avatar: '',
        avatar_url: '',
        role: 'normal',
        last_active_at: 1731000000,
        last_login_at: 1731000000,
        created_at: 1731000000,
        status: 'active',
        roles: [],
      })),
    ]

    await renderMembersPage()
    expect(screen.getByRole('button', { name: 'Member 20' })).toBeInTheDocument()

    membersRequest.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 500 }), {
        code: 'internal_server_error',
        message: 'Page load failed',
      }),
    )
    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('common.api.actionFailed')

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(await screen.findByRole('button', { name: 'Member 21' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('marks the member list busy while switching pages and clears it once loaded', async () => {
    const user = userEvent.setup()
    accounts = [
      ...structuredClone(defaultAccounts),
      ...Array.from({ length: 19 }, (_, index) => ({
        id: String(index + 3),
        name: `Member ${index + 3}`,
        email: `member${index + 3}@example.com`,
        avatar: '',
        avatar_url: '',
        role: 'normal',
        last_active_at: 1731000000,
        last_login_at: 1731000000,
        created_at: 1731000000,
        status: 'active',
        roles: [],
      })),
    ]

    await renderMembersPage()
    const deferredPage = createDeferred<{
      data: AccountWithRoleResponse[]
      total: number
      workspace_total: number
      workspace_pending: number
      page: number
      limit: number
      has_more: boolean
    }>()
    membersRequest.mockImplementationOnce(() => deferredPage.promise)

    await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))

    const tbody = screen.getAllByRole('rowgroup')[1]
    await waitFor(() => {
      expect(tbody).toHaveAttribute('aria-busy', 'true')
    })

    deferredPage.resolve({
      data: accounts.slice(20),
      total: accounts.length,
      workspace_total: accounts.length,
      workspace_pending: 0,
      page: 2,
      limit: 20,
      has_more: false,
    })

    expect(await screen.findByRole('button', { name: 'Member 21' })).toBeInTheDocument()
    expect(tbody).not.toHaveAttribute('aria-busy')
  })
})
