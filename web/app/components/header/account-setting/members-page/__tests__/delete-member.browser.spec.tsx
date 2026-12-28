import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, hold, installFakeApi } from '@/test/fake-api'
import { MembersPage } from '../index'

const flags = vi.hoisted(() => ({ contactsEnabled: vi.fn(() => false) }))
// boundary: switch the deployment feature flag per scenario.
vi.mock('@/features/contacts/management/feature-flag', () => ({
  isContactsManagementEnabled: flags.contactsEnabled,
}))
// Member routes take UUID path parameters; names stay readable for the accessible queries.
const memberId = (name: string) =>
  `00000000-0000-4000-8000-${String(['Alpha', 'Beta', 'Gamma'].indexOf(name) + 1).padStart(12, '0')}`
const member = (name: string): AccountWithRoleResponse => ({
  id: memberId(name),
  name,
  email: `${name}@example.com`,
  avatar: '',
  avatar_url: '',
  role: 'normal',
  roles: [],
  last_active_at: 1731000000,
  last_login_at: 1731000000,
  created_at: 1731000000,
  status: 'active',
})
beforeEach(() => {
  flags.contactsEnabled.mockReturnValue(false)
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
})
afterEach(() => vi.unstubAllGlobals())

type SetupOptions = {
  centrallyManaged?: boolean
  canManageContacts?: boolean
  rbacEnabled?: boolean
}

async function setup(
  ids: string[],
  {
    centrallyManaged = false,
    canManageContacts = false,
    rbacEnabled = centrallyManaged,
  }: SetupOptions = {},
) {
  let accounts = ids.map(member)
  const { queryClient } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
    features: { im_centrally_managed: centrallyManaged, members: { size: 0, limit: 0 } },
    systemFeatures: {
      deployment_edition: centrallyManaged ? 'ENTERPRISE' : 'COMMUNITY',
      rbac_enabled: rbacEnabled,
    },
    workspacePermissionKeys: [
      'workspace.member.manage',
      ...(canManageContacts ? ['contact.manage'] : []),
    ],
  })
  const features = queryClient.getQueryData(consoleQuery.features.get.queryKey())!
  const fake = installFakeApi({
    console: {
      features: { get: async () => features },
      workspaces: {
        byWorkspaceId: {
          members: { pendingInvitations: { get: async () => ({ invitations: [] }) } },
        },
        current: {
          members: {
            get: async () => ({ accounts }),
            byMemberId: {
              delete: async ({ params }) => {
                accounts = accounts.filter((item) => item.id !== params.member_id)
                return { result: 'success', tenant_id: 'tenant-1' }
              },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  const language = getAccessControlTemplateLanguage('en-US')
  await Promise.all([
    queryClient.query(
      consoleQuery.workspaces.current.members.get.queryOptions({
        input: { query: { language, page: 1, limit: 50 } },
        staleTime: 0,
      }),
    ),
    queryClient.query(
      consoleQuery.workspaces.byWorkspaceId.members.pendingInvitations.get.queryOptions({
        input: { params: { workspace_id: TEST_WORKSPACE_ID } },
        staleTime: 0,
      }),
    ),
  ])
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <MembersPage />
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
  )
  const open = async (id: string) => {
    await screen
      .getByRole('button', { name: `workspaceMembers.members.memberActions: ${id}`, exact: true })
      .click()
    await screen.getByRole('menuitem', { name: /members\.removeFromTeam$/ }).click()
    await expect.element(screen.getByRole('alertdialog')).toBeVisible()
    await expect.element(screen.getByRole('menu')).not.toBeInTheDocument()
  }
  return { screen, open, fake }
}

async function openRemovalWithoutContactOption(centrallyManaged: boolean, rbacEnabled: boolean) {
  flags.contactsEnabled.mockReturnValue(true)
  const { screen, open, fake } = await setup(['Alpha', 'Beta'], { centrallyManaged, rbacEnabled })
  await open('Alpha')
  const dialog = screen.getByRole('alertdialog')
  await expect.element(dialog.getByRole('checkbox')).not.toBeInTheDocument()
  const contactImpact = dialog.getByText(/^contacts\.memberRemoval\.contactRemovalImpact:/)

  async function confirmRemoval() {
    await screen.getByRole('button', { name: 'contacts.memberRemoval.remove', exact: true }).click()
    await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Beta', exact: true })).toHaveFocus()
    expect(
      fake.console.workspaces.current.members.byMemberId.delete,
    ).toHaveBeenCalledExactlyOnceWith({
      params: { member_id: memberId('Alpha') },
      query: { keep_as_platform_contact: false },
    })
  }

  return { contactImpact, confirmRemoval }
}

it('removes members from a self-managed workspace without showing a contact outcome', async () => {
  const { contactImpact, confirmRemoval } = await openRemovalWithoutContactOption(false, false)
  await expect.element(contactImpact).not.toBeInTheDocument()
  await confirmRemoval()
})

it.each([true, false])(
  'hides contact retention for an owner without contact.manage when RBAC is %s',
  async (rbacEnabled) => {
    const { contactImpact, confirmRemoval } = await openRemovalWithoutContactOption(
      true,
      rbacEnabled,
    )
    await expect.element(contactImpact).toBeVisible()
    await confirmRemoval()
  },
)

it('lets a built-in owner retain a contact when RBAC is disabled', async () => {
  flags.contactsEnabled.mockReturnValue(true)
  const { screen, open, fake } = await setup(['Alpha', 'Beta'], {
    centrallyManaged: true,
    rbacEnabled: false,
    canManageContacts: true,
  })
  await open('Alpha')
  const dialog = screen.getByRole('alertdialog')
  await dialog
    .getByRole('checkbox', {
      name: /^contacts\.memberRemoval\.addPlatformContact:/,
    })
    .click()
  await dialog.getByRole('button', { name: 'contacts.memberRemoval.remove', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.members.byMemberId.delete).toHaveBeenCalledExactlyOnceWith(
    {
      params: { member_id: memberId('Alpha') },
      query: { keep_as_platform_contact: true },
    },
  )
})

it('replaces the contact outcome and adds the member only when selected', async () => {
  flags.contactsEnabled.mockReturnValue(true)
  const { screen, open, fake } = await setup(['Alpha', 'Beta'], {
    centrallyManaged: true,
    canManageContacts: true,
  })
  const dialog = screen.getByRole('alertdialog')
  const add = dialog.getByRole('checkbox', {
    name: /^contacts\.memberRemoval\.addPlatformContact:/,
  })
  const removedFromContacts = dialog.getByText(/^contacts\.memberRemoval\.contactRemovalImpact:/)
  const addedToContacts = dialog.getByText(
    'contacts.memberRemoval.platformContactImpact:{"memberName":"Alpha","workspaceName":"Workspace"}',
  )
  const confirm = screen.getByRole('button', { name: 'contacts.memberRemoval.remove', exact: true })
  const remove = fake.console.workspaces.current.members.byMemberId.delete

  await open('Alpha')
  await expect.element(add).not.toBeChecked()
  await expect.element(removedFromContacts).toBeVisible()
  await expect.element(addedToContacts).not.toBeInTheDocument()
  await add.click()
  await expect.element(addedToContacts).toBeVisible()
  await expect.element(removedFromContacts).not.toBeInTheDocument()
  await add.click()
  await expect.element(removedFromContacts).toBeVisible()
  await expect.element(addedToContacts).not.toBeInTheDocument()
  await add.click()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  expect(remove).not.toHaveBeenCalled()

  await open('Alpha')
  await expect.element(add).not.toBeChecked()
  await confirm.click()
  await expect.element(dialog).not.toBeInTheDocument()

  await open('Beta')
  await add.click()
  await expect.element(add).toBeChecked()
  await confirm.click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(remove.mock.calls).toEqual([
    [{ params: { member_id: memberId('Alpha') }, query: { keep_as_platform_contact: false } }],
    [{ params: { member_id: memberId('Beta') }, query: { keep_as_platform_contact: true } }],
  ])
})

it('removes the member before a slow list refresh completes', async () => {
  const { screen, open, fake } = await setup(['Alpha', 'Beta'])
  await open('Alpha')
  const refresh = hold(fake.console.workspaces.current.members.get)
  await screen.getByRole('button', { name: /operation\.confirm$/ }).click()
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Alpha', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Beta', exact: true })).toHaveFocus()
  refresh.release()
})

it.each([
  { ids: ['Alpha', 'Beta', 'Gamma'], remove: 'Beta', next: 'Gamma' },
  { ids: ['Alpha', 'Beta'], remove: 'Beta', next: 'Alpha' },
  { ids: ['Alpha'], remove: 'Alpha', next: null },
])('returns focus after removing $remove from $ids', async ({ ids, remove, next }) => {
  const { screen, open } = await setup(ids)
  await open(remove)
  await screen.getByRole('button', { name: /operation\.confirm$/ }).click()
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: remove, exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(
      next ? screen.getByRole('button', { name: next, exact: true }) : screen.getByRole('region'),
    )
    .toHaveFocus()
})

it('keeps focus and blocks Escape/cancel during removal, then reports a retryable failure', async () => {
  const { screen, open, fake } = await setup(['Alpha'])
  const request = hold(fake.console.workspaces.current.members.byMemberId.delete)
  await open('Alpha')
  const confirm = screen.getByRole('button', { name: /operation\.confirm$/ })
  await confirm.click()
  await expect.element(confirm).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('button', { name: /operation\.cancel$/ })).toBeDisabled()
  await expect.element(screen.getByRole('alertdialog')).toBeVisible()
  await expect
    .poll(() => fake.console.workspaces.current.members.byMemberId.delete)
    .toHaveBeenCalledTimes(1)
  request.reject(apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'Server says why' }))
  await expect.element(screen.getByRole('alert')).toHaveTextContent('common.api.actionFailed')
  await confirm.click()
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect.element(screen.getByRole('region')).toHaveFocus()
})

it('returns to the menu button when cancelled', async () => {
  const { screen, open, fake } = await setup(['Alpha'])
  await open('Alpha')
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect
    .element(
      page.getByRole('button', {
        name: 'workspaceMembers.members.memberActions: Alpha',
        exact: true,
      }),
    )
    .toHaveFocus()
  expect(fake.console.workspaces.current.members.byMemberId.delete).not.toHaveBeenCalled()
})
