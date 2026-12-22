import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import type {
  BatchGetContactOptionsResponse,
  CurrentWorkspaceSummaryResponse,
  ListContactOptionsResponse,
  ListContactsResponse,
  WorkspaceMemberContactCountResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactElement } from 'react'
import { createTanstackQueryUtils } from '@orpc/tanstack-query'
import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createWorkspacePermissionsFixture } from '@/test/console/workspace-permissions'
import { createTestQueryClient } from '@/test/query-client'

export const contactApi = {
  features: vi.fn<() => Promise<GetFeaturesResponse>>(),
  summary: vi.fn<() => Promise<CurrentWorkspaceSummaryResponse>>(),
  contacts: vi.fn<() => Promise<ListContactsResponse>>(),
  memberContactCount: vi.fn<() => Promise<WorkspaceMemberContactCountResponse>>(),
  options:
    vi.fn<
      (input: {
        query: { keyword?: string; page?: number; limit?: number }
      }) => Promise<ListContactOptionsResponse>
    >(),
  batch:
    vi.fn<
      (input: { query: { contact_ids: string[] } }) => Promise<BatchGetContactOptionsResponse>
    >(),
}
export const testConsoleQuery = createTanstackQueryUtils({
  features: { get: contactApi.features },
  systemFeatures: { get: async () => createSystemFeaturesFixture() },
  workspaces: {
    current: {
      summary: { get: contactApi.summary },
      rbac: { myPermissions: { get: async () => createWorkspacePermissionsFixture() } },
      humanInput: {
        v2: {
          contacts: { get: contactApi.contacts },
          memberContacts: { count: { get: contactApi.memberContactCount } },
          contactOptions: { get: contactApi.options, batch: { get: contactApi.batch } },
        },
      },
    },
  },
})
export const contact = {
  id: 'contact-evan',
  name: 'Evan Zhang',
  email: 'evan@example.com',
  type: 'workspace' as const,
  im_providers: [],
}
export const organizationContact = {
  id: 'contact-amanda',
  name: 'Amanda Lin',
  email: 'amanda@example.com',
  type: 'platform' as const,
  im_providers: [],
}
export function resetContactApi() {
  contactApi.features
    .mockReset()
    .mockResolvedValue(createFeaturesFixture({ im_centrally_managed: true }))
  contactApi.contacts.mockReset().mockResolvedValue({ data: [], total: 7, page: 1, limit: 1 })
  contactApi.memberContactCount.mockReset().mockResolvedValue({ total: 7 })
  contactApi.options
    .mockReset()
    .mockResolvedValue({ data: [contact, organizationContact], total: 2, page: 1, limit: 20 })
  contactApi.batch.mockReset().mockImplementation(async ({ query }) => ({
    data: [contact, organizationContact].filter((contact) =>
      query.contact_ids.includes(contact.id),
    ),
  }))
}
export function renderContactOwner(
  ui: ReactElement,
  {
    rbacEnabled = true,
    role = 'normal',
    permissionKeys = [],
  }: {
    rbacEnabled?: boolean
    role?: CurrentWorkspaceSummaryResponse['role']
    permissionKeys?: readonly string[]
  } = {},
) {
  const client = createTestQueryClient()
  client.setQueryData(
    testConsoleQuery.systemFeatures.get.queryOptions().queryKey,
    createSystemFeaturesFixture({ rbac_enabled: rbacEnabled }),
  )
  client.setQueryData(testConsoleQuery.workspaces.current.summary.get.queryKey(), {
    id: 'workspace-1',
    name: 'QA workspace',
    role,
    plan: null,
    credits: null,
    max_active_requests: 0,
  } satisfies CurrentWorkspaceSummaryResponse)
  client.setQueryData(
    testConsoleQuery.workspaces.current.rbac.myPermissions.get.queryKey(),
    createWorkspacePermissionsFixture(permissionKeys),
  )
  const store = createStore()
  store.set(queryClientAtom, client)
  return {
    ...render(ui, {
      wrapper: ({ children }) => (
        <Provider store={store}>
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        </Provider>
      ),
    }),
    client,
  }
}
