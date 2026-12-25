import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useQueryState } from 'nuqs'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { ACCOUNT_SETTING_TAB as TAB } from '../constants'
import { settingsQueryParamName, settingsQueryParser } from '../query-params'
import { SettingsModal } from '../settings-modal'
// Transform both real dialog modules during collection, before the lazy routes open.
import '@/app/components/header/account-setting'
import '@/app/components/integrations/modal'

const renderWithConsoleQuery = createRouterTestRenderer(renderWithConsoleQueryWithoutRouter)

const featureFlags = vi.hoisted(() => ({ NEXT_PUBLIC_ENABLE_ACCESS_TOKEN: true }))
const imPlatformChunkGate = vi.hoisted(() => ({ wait: null as Promise<void> | null }))
vi.mock('@/features/contacts/im-platform/account-setting-page', async () => {
  if (imPlatformChunkGate.wait) await imPlatformChunkGate.wait
  return {
    ContactsImPlatformAccountSettingPage: () => <div>IM Platform Settings</div>,
  }
})
vi.mock('@/env', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/env')>()
  return {
    ...actual,
    env: {
      ...actual.env,
      get NEXT_PUBLIC_ENABLE_ACCESS_TOKEN() {
        return featureFlags.NEXT_PUBLIC_ENABLE_ACCESS_TOKEN
      },
    },
  }
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const emptyPolicies = async () => ({
    items: [],
    pagination: { current_page: 1, total_pages: 1, total_count: 0, per_page: 20 },
  })
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.networkAccessGroups.get': async () => ({
        tenant_id: 'workspace-1',
        entitled: true,
        groups: [],
      }),
      'workspaces.byWorkspaceId.members.pendingInvitations.get': async () => ({ invitations: [] }),
      'workspaces.current.members.get': async () => ({ accounts: [] }),
      'features.vectorSpace.get': async () => ({ size: 0, limit: 50, usage_unknown: false }),
      'billing.invoices.get': async () => ({ url: 'https://billing.example.com' }),
      'workspaces.customConfig.get': async () => ({
        remove_webapp_brand: false,
        replace_webapp_logo: null,
      }),
      'workspaces.current.rbac.roles.get': async () => ({
        data: [],
        pagination: { current_page: 1, total_pages: 1, total_count: 0, per_page: 20 },
      }),
      'workspaces.current.rbac.workspace.apps.accessPolicy.get': emptyPolicies,
      'workspaces.current.rbac.workspace.datasets.accessPolicy.get': emptyPolicies,
      'workspaces.current.rbac.workspace.agents.accessPolicy.get': emptyPolicies,
      'workspaces.current.rbac.rolePermissions.catalog.get': async () => ({ groups: [] }),
      'workspaces.current.rbac.rolePermissions.catalog.app.get': async () => ({ groups: [] }),
      'workspaces.current.rbac.rolePermissions.catalog.dataset.get': async () => ({ groups: [] }),
      'workspaces.current.rbac.rolePermissions.catalog.agent.get': async () => ({ groups: [] }),
      'resourceAccessTokens.get': async () => ({ data: [], total: 0, page: 1, limit: 20 }),
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: 'everyone',
        debug_permission: 'everyone',
      }),
    }),
  }
})

function PreferencesOpener() {
  const [destination, setDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  return (
    <button
      type="button"
      aria-pressed={destination === TAB.PREFERENCES}
      onClick={() => setDestination(TAB.PREFERENCES)}
    >
      Open preferences
    </button>
  )
}

function renderSettings(
  destination: string | null = TAB.MEMBERS,
  options: ConsoleQueryTestOptions = {},
) {
  const { wrapper: UrlProvider, onUrlUpdate } = createNuqsTestWrapper({
    searchParams: destination === null ? '?keep=value' : `?keep=value&settings=${destination}`,
    hasMemory: true,
  })
  const rendered = renderWithConsoleQuery(
    <UrlProvider>
      <PreferencesOpener />
      <SettingsModal />
    </UrlProvider>,
    {
      ...options,
      currentWorkspace: { role: 'owner', ...options.currentWorkspace },
      workspacePermissionKeys: options.workspacePermissionKeys ?? [
        'workspace.member.manage',
        'workspace.role.manage',
        'customization.manage',
        'billing.view',
      ],
      features: {
        billing: { subscription: { plan: 'sandbox' } },
        can_replace_logo: true,
        ...options.features,
      },
      systemFeatures: {
        deployment_edition: 'CLOUD',
        rbac_enabled: true,
        ...options.systemFeatures,
      },
    },
  )
  return { ...rendered, onUrlUpdate }
}

const findSettings = () => screen.findByRole('dialog', { name: 'navigation.settings.settings' })
const expectMembers = async () =>
  within(
    await screen.findByRole('region', { name: 'navigation.settings.members', busy: false }),
  ).getByRole('columnheader', { name: 'workspaceMembers.members.name' })

it('exposes the Members content title as a heading', async () => {
  renderSettings()
  const dialog = await findSettings()
  expect(
    within(dialog).getByRole('heading', { name: 'navigation.settings.members', level: 3 }),
  ).toBeVisible()
})

it('places Roles & Permissions directly below Members in the settings sidebar', async () => {
  renderSettings(TAB.MEMBERS, {
    workspacePermissionKeys: ['workspace.member.manage', 'workspace.role.manage', 'channel.manage'],
  })
  const dialog = await findSettings()
  const membersButton = within(dialog).getByRole('button', { name: 'navigation.settings.members' })
  const rolesButton = within(dialog).getByRole('button', {
    name: 'navigation.settings.rolesAndPermissions',
  })
  const ipPoliciesButton = within(dialog).getByRole('button', {
    name: 'common.settings.ipPolicies',
  })

  expect(membersButton.nextElementSibling).toBe(rolesButton)
  expect(rolesButton.nextElementSibling).toBe(ipPoliciesButton)
})

beforeEach(() => {
  featureFlags.NEXT_PUBLIC_ENABLE_ACCESS_TOKEN = true
  imPlatformChunkGate.wait = null
})

it('opens preferences from the URL control, switches real pages, and closes with shallow replace updates', async () => {
  const user = userEvent.setup()
  const { onUrlUpdate } = renderSettings(null)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Open preferences' }))
  const dialog = await findSettings()
  expect(within(dialog).getByText('common.theme.label')).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { current: 'page' })).toHaveAccessibleName(
    'navigation.settings.preferences',
  )
  expect(onUrlUpdate.mock.lastCall?.[0]).toMatchObject({
    options: { history: 'replace', shallow: true },
  })

  const destinations = [
    {
      name: 'navigation.settings.members',
      tab: TAB.MEMBERS,
      content: 'workspaceMembers.members.name',
    },
    {
      name: 'navigation.settings.rolesAndPermissions',
      tab: TAB.ROLES_AND_PERMISSIONS,
      content: 'permission.role.workspaceRoles.description',
    },
    {
      name: 'navigation.settings.accessToken',
      tab: TAB.ACCESS_TOKEN,
      content: 'accountSettings.resourceAccessToken.empty',
    },
    { name: 'custom.custom', tab: TAB.CUSTOM, content: 'custom.webapp.changeLogo' },
    {
      name: 'appLog.archives.title',
      tab: TAB.WORKFLOW_LOG_ARCHIVES,
      content: 'appLog.archives.upgradeTip.title',
    },
    {
      name: 'navigation.settings.billing',
      tab: TAB.BILLING,
      content: 'billing.plans.sandbox.name',
    },
  ]
  for (const { name, tab, content } of destinations) {
    await user.click(within(dialog).getByRole('button', { name }))
    await waitFor(() => expect(within(dialog).getByText(content)).toBeInTheDocument())
    expect(within(dialog).getByRole('button', { current: 'page' })).toHaveAccessibleName(name)
    await waitFor(() =>
      expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(tab),
    )
  }
  expect(
    within(dialog).getByRole('heading', { name: 'navigation.settings.billing', level: 3 }),
  ).toBeInTheDocument()
  expect(
    within(dialog).getByRole('heading', { name: 'billing.plans.sandbox.name', level: 4 }),
  ).toBeInTheDocument()
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  const update = onUrlUpdate.mock.lastCall?.[0]
  expect(update?.searchParams.has('settings')).toBe(false)
  expect(update?.searchParams.get('keep')).toBe('value')
  expect(update?.options).toMatchObject({ history: 'replace', shallow: true })
})

it('opens workspace usage limits from the settings navigation', async () => {
  const user = userEvent.setup()
  const { onUrlUpdate } = renderSettings(TAB.MEMBERS, {
    currentWorkspace: { max_active_requests: 5 },
  })
  const dialog = await findSettings()

  await user.click(within(dialog).getByRole('button', { name: 'navigation.settings.usageLimits' }))

  expect(
    await within(dialog).findByRole('spinbutton', {
      name: 'common.usageLimits.maxActiveRequests.label',
    }),
  ).toHaveValue(5)
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(TAB.USAGE_LIMITS),
  )
})

it('opens a permission set link on its tab of the roles page and links the roles tab back', async () => {
  const user = userEvent.setup()
  const { onUrlUpdate } = renderSettings(TAB.PERMISSION_SET, {
    systemFeatures: { deployment_edition: 'ENTERPRISE' },
  })
  const dialog = await findSettings()
  expect(within(dialog).getByRole('button', { current: 'page' })).toHaveAccessibleName(
    'navigation.settings.rolesAndPermissions',
  )
  expect(
    await within(dialog).findByRole('tab', { name: 'navigation.settings.permissionSet' }),
  ).toHaveAttribute('aria-selected', 'true')
  await user.click(within(dialog).getByRole('tab', { name: 'permission.role.tab' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
      TAB.ROLES_AND_PERMISSIONS,
    ),
  )
})

it('hides the permission set tab and falls back to roles on Cloud', async () => {
  renderSettings(TAB.PERMISSION_SET, {
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true },
  })
  const dialog = await findSettings()
  expect(within(dialog).getByRole('button', { current: 'page' })).toHaveAccessibleName(
    'navigation.settings.rolesAndPermissions',
  )
  expect(
    await within(dialog).findByText('permission.role.workspaceRoles.description'),
  ).toBeInTheDocument()
  expect(
    within(dialog).queryByRole('tab', { name: 'navigation.settings.permissionSet' }),
  ).not.toBeInTheDocument()
  expect(within(dialog).queryByRole('tab', { name: 'permission.role.tab' })).not.toBeInTheDocument()
})

it.each([
  {
    reason: 'RBAC is disabled',
    tab: TAB.PERMISSION_SET,
    options: { systemFeatures: { rbac_enabled: false } },
  },
  {
    reason: 'role management permission is missing',
    tab: TAB.ROLES_AND_PERMISSIONS,
    options: { workspacePermissionKeys: [] },
  },
])(
  'hides role navigation and renders members for a direct role destination when $reason',
  async ({ tab, options }) => {
    renderSettings(tab, options)
    const dialog = await findSettings()
    expect(await expectMembers()).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'navigation.settings.rolesAndPermissions' }),
    ).not.toBeInTheDocument()
    expect(
      within(dialog).getByRole('button', { name: 'navigation.settings.accessToken' }),
    ).toBeInTheDocument()
  },
)

it.each(['feature disabled', 'admin workspace role'])(
  'rejects direct access tokens with %s',
  async (reason) => {
    featureFlags.NEXT_PUBLIC_ENABLE_ACCESS_TOKEN = reason !== 'feature disabled'
    renderSettings(TAB.ACCESS_TOKEN, {
      currentWorkspace: { role: reason === 'admin workspace role' ? 'admin' : 'owner' },
    })
    const dialog = await findSettings()
    expect(await expectMembers()).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'navigation.settings.accessToken' }),
    ).not.toBeInTheDocument()
    expect(
      within(dialog).queryByPlaceholderText(
        'accountSettings.resourceAccessToken.searchPlaceholder',
      ),
    ).not.toBeInTheDocument()
  },
)

it.each([
  {
    reason: 'Community edition',
    options: { systemFeatures: { deployment_edition: 'COMMUNITY' as const } },
  },
  {
    reason: 'an admin without role-management permission under RBAC',
    options: {
      currentWorkspace: { role: 'admin' as const },
      workspacePermissionKeys: [],
    },
  },
  {
    reason: 'a regular member when RBAC is disabled',
    options: {
      currentWorkspace: { role: 'normal' as const },
      systemFeatures: { rbac_enabled: false },
    },
  },
])('hides archives and rejects their direct destination for $reason', async ({ options }) => {
  renderSettings(TAB.WORKFLOW_LOG_ARCHIVES, options)
  const dialog = await findSettings()
  expect(await expectMembers()).toBeInTheDocument()
  expect(
    within(dialog).queryByRole('button', { name: 'appLog.archives.title' }),
  ).not.toBeInTheDocument()
  expect(within(dialog).queryByText('appLog.archives.upgradeTip.title')).not.toBeInTheDocument()
})

it('opens archives for a member with role-management permission under RBAC regardless of legacy role', async () => {
  renderSettings(TAB.WORKFLOW_LOG_ARCHIVES, {
    currentWorkspace: { role: 'normal' },
    workspacePermissionKeys: ['workspace.role.manage'],
  })
  const dialog = await findSettings()
  expect(await within(dialog).findByText('appLog.archives.upgradeTip.title')).toBeInTheDocument()
  expect(
    within(dialog).getByRole('button', { name: 'appLog.archives.title', current: 'page' }),
  ).toBeInTheDocument()
})

it('allows regular members to read billing without management permissions', async () => {
  renderSettings(TAB.BILLING, {
    currentWorkspace: { role: 'normal' },
    workspacePermissionKeys: ['billing.view'],
  })
  const dialog = await findSettings()
  expect(await within(dialog).findByText('billing.plans.sandbox.name')).toBeInTheDocument()
  expect(
    within(dialog).getByRole('button', { name: 'navigation.settings.billing' }),
  ).toBeInTheDocument()
  expect(
    within(dialog).queryByRole('link', { name: /billing.viewBillingTitle/ }),
  ).not.toBeInTheDocument()
})

it('exposes the customization page and preview through heading navigation', async () => {
  renderSettings(TAB.CUSTOM)
  const dialog = await findSettings()
  expect(within(dialog).getByRole('heading', { level: 2 })).toHaveAccessibleName(
    'navigation.settings.settings',
  )
  expect(within(dialog).getByRole('heading', { level: 3 })).toHaveAccessibleName('custom.custom')
  expect(
    await within(dialog).findByRole('heading', {
      level: 4,
      name: 'appOverview.overview.appInfo.preview',
    }),
  ).toBeInTheDocument()
})

it.each([
  {
    reason: 'dataset operators when RBAC is disabled',
    options: {
      currentWorkspace: { role: 'dataset_operator' as const },
      systemFeatures: { rbac_enabled: false },
    },
  },
  {
    reason: 'members without billing view permission under RBAC',
    options: {
      currentWorkspace: { role: 'owner' as const },
      workspacePermissionKeys: [],
    },
  },
  {
    reason: 'Community edition',
    options: { systemFeatures: { deployment_edition: 'COMMUNITY' as const } },
  },
])('hides billing and falls back to preferences for $reason', async ({ options }) => {
  renderSettings(TAB.BILLING, options)
  const dialog = await findSettings()
  expect(within(dialog).getByText('common.theme.label')).toBeInTheDocument()
  expect(
    within(dialog).queryByRole('button', { name: 'navigation.settings.billing' }),
  ).not.toBeInTheDocument()
  expect(within(dialog).queryByText('billing.plans.sandbox.name')).not.toBeInTheDocument()
})

async function openMembersWithCustomizationConfig(
  edition: 'CLOUD' | 'COMMUNITY',
  canReplaceLogo: boolean,
) {
  renderSettings(TAB.MEMBERS, {
    workspacePermissionKeys: [],
    features: { can_replace_logo: canReplaceLogo },
    systemFeatures: { deployment_edition: edition },
  })
  return findSettings()
}

it.each([
  { edition: 'CLOUD' as const, canReplaceLogo: false },
  { edition: 'COMMUNITY' as const, canReplaceLogo: true },
])(
  'shows customization for $edition when logo=$canReplaceLogo',
  async ({ edition, canReplaceLogo }) => {
    const dialog = await openMembersWithCustomizationConfig(edition, canReplaceLogo)
    expect(within(dialog).getByRole('button', { name: 'custom.custom' })).toBeInTheDocument()
  },
)

it('hides customization for COMMUNITY when logo=false', async () => {
  const dialog = await openMembersWithCustomizationConfig('COMMUNITY', false)
  expect(within(dialog).queryByRole('button', { name: 'custom.custom' })).not.toBeInTheDocument()
})

it('opens an integration destination and updates the URL through its real sidebar', async () => {
  const user = userEvent.setup()
  const { onUrlUpdate } = renderSettings('custom-tool')
  const dialog = await screen.findByRole('dialog', { name: 'navigation.settings.integrations' })
  await user.click(within(dialog).getByRole('button', { name: 'navigation.common.workflowAsTool' }))
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe('workflow-tool'),
  )
  expect(await within(dialog).findByText('tools.workflowToolEmpty.title')).toBeInTheDocument()
  expect(onUrlUpdate.mock.lastCall?.[0].options).toMatchObject({
    history: 'replace',
    shallow: true,
  })
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.has('settings')).toBe(false)
})

it('ignores an invalid settings destination', () => {
  renderSettings('unknown')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

async function openIpPoliciesForRole(role: 'owner' | 'admin' | 'editor') {
  renderSettings(TAB.IP_POLICIES, { currentWorkspace: { role } })
  const dialog = await findSettings()
  expect(
    await within(dialog).findByRole('heading', { name: 'common.settings.ipPolicyEmptyTitle' }),
  ).toBeInTheDocument()
  expect(
    within(dialog).getByRole('button', { name: 'common.settings.ipPolicies' }),
  ).toBeInTheDocument()
  expect(
    within(dialog).getByRole('heading', { name: 'common.settings.ipPolicies' }),
  ).toBeInTheDocument()
  return dialog
}

it.each(['owner', 'admin'] as const)(
  'opens IP Policies with creation controls for %s',
  async (role) => {
    const dialog = await openIpPoliciesForRole(role)
    expect(
      within(dialog).getByRole('button', { name: 'common.settings.ipPolicyEmptyCreate' }),
    ).toBeInTheDocument()
  },
)

it('opens IP Policies without creation controls for editor', async () => {
  const dialog = await openIpPoliciesForRole('editor')
  expect(
    within(dialog).queryByRole('button', { name: 'common.settings.ipPolicyEmptyCreate' }),
  ).not.toBeInTheDocument()
})

it.each(['normal', 'dataset_operator'] as const)(
  'hides IP Policies and rejects its direct destination for %s',
  async (role) => {
    renderSettings(TAB.IP_POLICIES, { currentWorkspace: { role } })
    const dialog = await findSettings()
    expect(await expectMembers()).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'common.settings.ipPolicies' }),
    ).not.toBeInTheDocument()
    expect(within(dialog).queryByText('common.settings.ipPolicyEmptyTitle')).not.toBeInTheDocument()
  },
)

it('keeps the active settings panel mounted without flashing fallback while switching to a suspending tab', async () => {
  const user = userEvent.setup()
  const chunkDeferred = createDeferred()
  imPlatformChunkGate.wait = chunkDeferred.promise

  const { onUrlUpdate } = renderSettings(TAB.PREFERENCES, {
    workspacePermissionKeys: ['channel.manage'],
  })
  const dialog = await findSettings()
  expect(within(dialog).getByText('common.theme.label')).toBeInTheDocument()

  await user.click(within(dialog).getByRole('button', { name: 'contacts.imPlatform.title' }))

  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(TAB.IM_PLATFORM),
  )
  expect(within(dialog).getByText('common.theme.label')).toBeInTheDocument()
  expect(within(dialog).queryByRole('progressbar')).not.toBeInTheDocument()

  chunkDeferred.resolve()
  expect(await within(dialog).findByText('IM Platform Settings')).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { current: 'page' })).toHaveAccessibleName(
    'contacts.imPlatform.title',
  )
})
