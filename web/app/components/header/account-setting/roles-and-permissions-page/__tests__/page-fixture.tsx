import type {
  AccessMatrixItem,
  AccountWithRoleResponse,
  PermissionCatalogItem,
  RbacResourceType,
  RbacRole,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import { render } from 'vitest-browser-react'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { prefetchQuery } from '@/service/prefetch-query'
import { TEST_ROLE_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { ACCOUNT_SETTING_TAB } from '../../constants'
import { permissionSetListOptions, roleCatalogOptions, roleListOptions } from '../queries'
import { PageHarness } from './page-harness'

type SystemFeatures = NonNullable<Parameters<typeof createConsoleQueryWrapper>[0]>['systemFeatures']
type Features = Parameters<typeof createConsoleQueryWrapper>[0] extends infer Options
  ? Options extends { features?: infer F }
    ? F
    : never
  : never

const uuid = (index: number) => `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`

export const customRole: RbacRole = {
  id: TEST_ROLE_ID,
  tenant_id: TEST_WORKSPACE_ID,
  type: 'workspace',
  category: 'global_custom',
  name: 'Support',
  description: 'Answers customers',
  is_builtin: false,
  permission_keys: ['workspace.member.manage'],
  role_tag: '',
}

const editorRole: RbacRole = {
  ...customRole,
  id: uuid(1),
  category: 'global_system_default',
  name: 'Editor',
  is_builtin: true,
  permission_keys: ['app.acl.preview', 'app.acl.edit', 'app.acl.delete'],
  role_tag: 'editor',
}

const item = (key: string): PermissionCatalogItem => ({ key, name: key, description: '' })

const resourceKeys: Record<RbacResourceType, string[]> = {
  app: ['app.acl.preview', 'app.acl.edit', 'app.acl.delete'],
  dataset: ['dataset.acl.preview', 'dataset.acl.edit', 'dataset.acl.delete'],
  agent: ['agent.acl.preview', 'agent.acl.edit', 'agent.acl.delete'],
}

export function permissionSet(
  resourceType: RbacResourceType,
  {
    index,
    roles = [],
    ...policy
  }: { index: number; roles?: RbacRole[] } & Partial<NonNullable<AccessMatrixItem['policy']>>,
) {
  return {
    policy: createAccessPolicyFixture({ id: uuid(index), resource_type: resourceType, ...policy }),
    accounts: [],
    roles: roles.map((role) => ({
      binding_id: uuid(index + 500),
      role_id: role.id,
      role_name: role.name,
    })),
  }
}

const builtinSets = (resourceType: RbacResourceType, index: number) => {
  const [preview, edit] = resourceKeys[resourceType]
  return [
    permissionSet(resourceType, {
      index,
      policy_key: `${resourceType}.full_access`,
      name: `${resourceType} full`,
      is_builtin: true,
      permission_keys: resourceKeys[resourceType],
    }),
    permissionSet(resourceType, {
      index: index + 1,
      policy_key: `${resourceType}.can_edit`,
      name: `${resourceType} editing`,
      is_builtin: true,
      permission_keys: [edit!],
      roles: resourceType === 'dataset' ? [editorRole] : [],
    }),
    permissionSet(resourceType, {
      index: index + 2,
      policy_key: `${resourceType}.can_preview`,
      name: `${resourceType} preview`,
      is_builtin: true,
      permission_keys: [preview!],
      roles: resourceType === 'dataset' ? [editorRole] : [],
    }),
  ]
}

export const createWorkspaceData = () => ({
  roles: [editorRole, customRole],
  members: ['Alice', 'Bob'].map((name): AccountWithRoleResponse => ({
    id: name,
    name,
    email: `${name.toLowerCase()}@example.com`,
    avatar_url: null,
    role: 'normal',
    roles: [{ id: customRole.id, name: customRole.name }],
    status: 'active',
  })),
  sets: {
    app: builtinSets('app', 100),
    dataset: builtinSets('dataset', 200),
    agent: builtinSets('agent', 300),
  },
})

/** Answers the page from `data()`, which writes change the way the server does. */
export function workspaceApi(data: () => ReturnType<typeof createWorkspaceData>) {
  const sets = (resourceType: RbacResourceType) => async () => ({
    items: data().sets[resourceType],
    pagination: {
      current_page: 1,
      total_pages: 1,
      total_count: data().sets[resourceType].length,
      per_page: 100,
    },
  })
  const resourceCatalog = (resourceType: RbacResourceType) => async () => ({
    groups: [
      {
        group_key: resourceType,
        group_name: resourceType,
        permissions: [
          ...resourceKeys[resourceType],
          ...(resourceType === 'app' ? ['app.acl.log_and_annotation'] : []),
        ].map(item),
      },
    ],
  })

  return {
    members: { get: async () => ({ accounts: data().members }) },
    rbac: {
      roles: {
        get: async () => ({
          data: data().roles,
          pagination: {
            current_page: 1,
            total_pages: 1,
            total_count: data().roles.length,
            per_page: 100,
          },
        }),
        post: async ({ body }: { body: Partial<RbacRole> }) => {
          const saved = { ...customRole, ...body, id: uuid(9) }
          data().roles.push(saved)
          return saved
        },
        byRoleId: {
          put: async ({
            params,
            body,
          }: {
            params: { role_id: string }
            body: Partial<RbacRole>
          }) => {
            const saved = { ...customRole, ...body, id: params.role_id }
            data().roles = data().roles.map((role) => (role.id === saved.id ? saved : role))
            return saved
          },
          delete: async ({ params }: { params: { role_id: string } }) => {
            data().roles = data().roles.filter((role) => role.id !== params.role_id)
            return { result: 'success' }
          },
          copy: {
            post: async ({ params }: { params: { role_id: string } }) => {
              const source = data().roles.find((role) => role.id === params.role_id)!
              const saved = {
                ...source,
                id: uuid(8),
                name: `${source.name} copy`,
                is_builtin: false,
              }
              data().roles.push(saved)
              return saved
            },
          },
        },
      },
      rolePermissions: {
        catalog: {
          get: async () => ({
            groups: [
              {
                group_key: 'workspace',
                group_name: 'Workspace',
                permissions: [
                  item('workspace.member.manage'),
                  item('workspace.role.manage'),
                  item('ip_policy.view'),
                  item('ip_policy.manage'),
                  item('customization.manage'),
                  item('billing.manage'),
                  item('billing.subscription.manage'),
                ],
              },
              {
                group_key: 'app',
                group_name: 'Apps',
                permissions: [
                  item('app.create_and_management'),
                  item('app.acl.monitor'),
                  ...resourceKeys.app.map(item),
                ],
              },
              {
                group_key: 'dataset',
                group_name: 'Knowledge bases',
                permissions: resourceKeys.dataset.map(item),
              },
              {
                group_key: 'agent',
                group_name: 'Agents',
                permissions: resourceKeys.agent.map(item),
              },
            ],
          }),
          app: { get: resourceCatalog('app') },
          dataset: { get: resourceCatalog('dataset') },
          agent: { get: resourceCatalog('agent') },
        },
      },
      workspace: {
        apps: { accessPolicy: { get: sets('app') } },
        datasets: { accessPolicy: { get: sets('dataset') } },
        agents: { accessPolicy: { get: sets('agent') } },
      },
    },
  }
}

export async function renderPage({
  tab = ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS,
  systemFeatures,
  features,
  retry = false,
  prefetch = false,
}: {
  tab?: ComponentProps<typeof PageHarness>['initialTab']
  systemFeatures?: SystemFeatures
  features?: Features
  /** Repeats failed requests the way the app does. */
  retry?: boolean
  /** Preloads the Suspense role/catalog queries so tests that do not assert skeletons skip React's fallback throttle. */
  prefetch?: boolean
} = {}) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true, ...systemFeatures },
    features:
      features === undefined ? { billing: { subscription: { plan: 'professional' } } } : features,
    workspacePermissionKeys: ['workspace.role.manage'],
  })
  const { wrapper: UrlProvider, onUrlUpdate } = createNuqsTestWrapper()
  onTestFinished(() => queryClient.clear())
  if (retry)
    queryClient.setDefaultOptions({
      queries: { ...queryClient.getDefaultOptions().queries, retry: 3, retryDelay: 60_000 },
    })
  if (prefetch) {
    const language = getAccessControlTemplateLanguage('en-US')
    await Promise.all([
      prefetchQuery(queryClient, roleListOptions(language)),
      prefetchQuery(queryClient, permissionSetListOptions('app', language)),
      prefetchQuery(queryClient, permissionSetListOptions('dataset', language)),
      prefetchQuery(queryClient, permissionSetListOptions('agent', language)),
      prefetchQuery(queryClient, roleCatalogOptions()),
    ])
  }
  const screen = await render(
    <Providers>
      <UrlProvider>
        <PageHarness initialTab={tab} />
      </UrlProvider>
    </Providers>,
  )
  return { screen, queryClient, onUrlUpdate }
}
