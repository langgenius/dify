import type { ExternalAgentAssetResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { TagResponse } from '@dify/contracts/api/console/tags/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AgentPermission } from '@/features/agent-v2/acl'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { createRosterFixture, resetRoster, server, vendorId } from './external-roster-fixture'

vi.unmock('react-i18next')

const emptyDifyRoster = {
  data: [],
  page: 1,
  limit: 20,
  total: 0,
  has_more: false,
  publication_counts: { drafts: 0, published: 0 },
}

const fakeApi = setupFakeApi({
  console: {
    agent: { get: () => emptyDifyRoster },
    externalAgents: {
      get: () => ({
        items: [],
        page: 1,
        limit: 20,
        total: 0,
        enabled_count: 0,
        disabled_count: 0,
      }),
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        get: () => createExternalAgentDetail(),
        references: { get: () => createExternalAgentReferences() },
        info: { patch: () => createExternalAgentAsset() },
        enabled: { put: () => createExternalAgentAsset() },
        delete: () => undefined,
      },
    },
    tags: {
      get: () => [],
      byTagId: { delete: () => undefined },
    },
    tagBindings: {
      post: () => ({ result: 'success' }),
      remove: { post: () => ({ result: 'success' }) },
    },
  },
})

function api() {
  const { agent, externalAgents, tags, tagBindings } = fakeApi.console
  const asset = externalAgents.byAgentId
  return {
    list: externalAgents.get,
    capabilities: externalAgents.capabilities.get,
    detail: asset.get,
    references: asset.references.get,
    info: asset.info.patch,
    enabled: asset.enabled.put,
    remove: asset.delete,
    difyList: agent.get,
    tags: tags.get,
    deleteTag: tags.byTagId.delete,
    bind: tagBindings.post,
    unbind: tagBindings.remove.post,
  }
}

const research = { id: '00000000-0000-4000-8000-000000000011', name: 'Research', type: 'agent' }
const finance = { id: '00000000-0000-4000-8000-000000000012', name: 'Finance', type: 'agent' }
let catalog: (typeof research)[]
const card = (name: string) => page.getByRole('listitem', { name, exact: true })

async function setup(options?: Parameters<typeof createRosterFixture>[0]) {
  await page.viewport(1440, 900)
  const fixture = await createRosterFixture(options)
  const { NavigationProvider } = createTestNavigation({
    url: `/agents${options?.searchParams ?? ''}`,
  })
  const rendered = await render(<NavigationProvider>{fixture.ui}</NavigationProvider>)
  onTestFinished(async () => {
    await rendered.unmount()
    fixture.queryClient.clear()
  })
  return fixture
}

beforeEach(() => {
  resetRoster(api())
  api().difyList.mockReturnValue(emptyDifyRoster)
  catalog = [research, finance]
  api()
    .tags.mockReset()
    .mockImplementation(async () => catalog)
  api()
    .deleteTag.mockReset()
    .mockImplementation(async ({ params }) => {
      catalog = catalog.filter((tag) => tag.id !== params.tag_id)
    })
  server.assets = server.assets.map((asset) => ({
    ...asset,
    tags: [research],
    created_by: asset.id === vendorId ? '33333333-3333-4333-8333-333333333333' : asset.created_by,
    permission_keys: asset.id === vendorId ? [AgentPermission.Edit] : [],
  }))
  api()
    .bind.mockReset()
    .mockImplementation(async ({ body }) => {
      server.assets = server.assets.map((asset) =>
        asset.id === body.target_id
          ? {
              ...asset,
              tags: [...asset.tags, ...catalog.filter((tag) => body.tag_ids.includes(tag.id))],
            }
          : asset,
      )
      return { result: 'success' }
    })
  api().unbind.mockReset().mockResolvedValue({ result: 'success' })
})

it('lets an Editor classify a disabled External Agent using its resource permission without granting management actions', async () => {
  await setup({ role: 'editor', workspacePermissionKeys: ['agent.tag.manage'] })
  const vendor = card('Vendor Screening Agent')
  const selector = vendor.getByRole('combobox', {
    name: 'Research: Vendor Screening Agent',
    exact: true,
  })
  await selector.click()
  await page.getByRole('option', { name: 'Finance', exact: true }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .element(
      vendor.getByRole('combobox', {
        name: 'Research, Finance: Vendor Screening Agent',
        exact: true,
      }),
    )
    .toBeVisible()
  expect(api().bind).toHaveBeenCalledExactlyOnceWith({
    body: {
      tag_ids: [finance.id],
      target_id: vendorId,
      type: 'agent',
    },
  })
  expect(api().unbind).not.toHaveBeenCalled()
  await expect
    .element(page.getByRole('button', { name: 'Connect external agent', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(vendor.getByRole('button', { name: /More actions/ })).not.toBeInTheDocument()
  expect(api().info).not.toHaveBeenCalled()
  expect(api().enabled).not.toHaveBeenCalled()
  expect(api().remove).not.toHaveBeenCalled()
})

it('collapses tags that do not fit and keeps all five selected in the picker', async () => {
  const names = [
    'Vendor Compliance Review 供应商合规审查与风险评估',
    'Frontend',
    'Operations',
    'Design',
    'Support',
  ]
  catalog = names.map((name, index) => ({
    ...research,
    id: `00000000-0000-4000-8000-00000000002${index}`,
    name,
  }))
  server.assets = server.assets.map((asset) =>
    asset.id === vendorId ? { ...asset, tags: catalog } : asset,
  )
  await setup({ role: 'editor' })

  const selector = card('Vendor Screening Agent').getByRole('combobox', {
    name: `${names.join(', ')}: Vendor Screening Agent`,
    exact: true,
  })
  await page.viewport(1001, 873)
  await expect.element(selector.getByText('+3', { exact: true })).toBeVisible()
  await expect.element(selector.getByText('Frontend', { exact: true })).toBeVisible()
  await expect.element(selector.getByText('Operations', { exact: true })).not.toBeVisible()

  await page.viewport(550, 873)
  await expect.element(selector.getByText('Support', { exact: true })).toBeVisible()
  await expect.element(selector.getByText(/^\+[1-9]\d*$/)).not.toBeInTheDocument()

  await page.viewport(1001, 873)
  await expect.element(selector.getByText('+3', { exact: true })).toBeVisible()
  await selector.click()
  for (const name of names) {
    await expect
      .element(page.getByRole('option', { name, exact: true }))
      .toHaveAttribute('aria-selected', 'true')
  }
})

it('keeps tags read-only when the asset has no edit grant even for a workspace manager', async () => {
  await setup({ role: 'owner', workspacePermissionKeys: ['agent.tag.manage'] })
  const contract = card('Contract Review Agent')
  await expect
    .element(
      contract.getByRole('combobox', { name: 'Research: Contract Review Agent', exact: true }),
    )
    .not.toBeInTheDocument()
  await contract
    .getByRole('button', { name: 'Research: Contract Review Agent', exact: true })
    .click()
  const tags = page.getByRole('dialog', { name: 'Tags: Contract Review Agent', exact: true })
  await expect.element(tags.getByRole('listitem')).toHaveTextContent('Research')
  expect(api().bind).not.toHaveBeenCalled()
  expect(api().unbind).not.toHaveBeenCalled()
})

it('keeps sorting while paging tag results and clearing all filters without a search', async () => {
  const matches: ExternalAgentAssetResponse[] = Array.from({ length: 20 }, (_, index) =>
    createExternalAgentAsset({
      id: `55555555-5555-4555-8555-${String(index + 1).padStart(12, '0')}`,
      name: `Matching Agent ${index + 1}`,
      tags: [research],
    }),
  )
  const later = createExternalAgentAsset({
    id: '55555555-5555-4555-8555-000000000021',
    name: 'Later matching Agent',
    tags: [research],
  })
  api().list.mockImplementation(async (input) => {
    const query = input?.query
    const both = query?.tag_ids?.length === 2
    return {
      items: both ? [] : query?.page === 2 ? [later] : matches,
      total: both ? 0 : 21,
      enabled_count: both ? 0 : 21,
      disabled_count: 1,
      limit: 20,
      page: query?.page ?? 1,
    }
  })
  const { onUrlUpdate } = await setup({
    searchParams: `?external_tag_ids=${research.id}&external_status=enabled&external_connected_by_me=true&external_sort_by=earliest_created`,
  })
  await expect.element(card('Matching Agent 1')).toBeVisible()
  await page.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect.element(card('Later matching Agent')).toBeVisible()
  expect(api().list).toHaveBeenLastCalledWith({
    query: {
      page: 2,
      limit: 20,
      tag_ids: [research.id],
      enabled: true,
      connected_by_me: true,
      sort_by: 'created_at',
      sort_order: 'asc',
    },
  })
  await page.getByRole('combobox', { name: 'Research', exact: true }).click()
  await page.getByRole('option', { name: 'Finance', exact: true }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .element(page.getByRole('button', { name: 'Clear filters', exact: true }))
    .toBeVisible()
  expect(api().list).toHaveBeenLastCalledWith({
    query: {
      page: 1,
      limit: 20,
      tag_ids: [research.id, finance.id],
      enabled: true,
      connected_by_me: true,
      sort_by: 'created_at',
      sort_order: 'asc',
    },
  })
  await expect.element(page.getByRole('radio', { name: 'Enabled 0', exact: true })).toBeChecked()
  await expect.element(page.getByRole('radio', { name: 'Disabled 1', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect.element(card('Matching Agent 1')).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'All', exact: true })).toBeChecked()
  await expect.element(page.getByRole('radio', { name: 'All', exact: true })).toHaveFocus()
  await expect
    .element(page.getByRole('checkbox', { name: 'Connected by me', exact: true }))
    .not.toBeChecked()
  expect(api().list).toHaveBeenLastCalledWith({
    query: {
      page: 1,
      limit: 20,
      connected_by_me: false,
      sort_by: 'created_at',
      sort_order: 'asc',
    },
  })
  expect(Object.fromEntries(onUrlUpdate.mock.lastCall?.[0].searchParams ?? [])).toEqual({
    external_sort_by: 'earliest_created',
  })
})

it('reconciles bookmarked tags with the shared catalog and drops a deleted selected tag', async () => {
  const pending = createDeferred<TagResponse[]>()
  api().tags.mockReturnValue(pending.promise)
  const { onUrlUpdate } = await setup({
    role: 'editor',
    workspacePermissionKeys: ['agent.tag.manage'],
    searchParams: `?external_tag_ids=invalid;00000000-0000-4000-8000-000000000013;${research.id};${finance.id}&layout=grid`,
  })
  pending.resolve(catalog)
  api().tags.mockImplementation(async () => catalog)
  await expect
    .element(page.getByRole('combobox', { name: 'Research, Finance', exact: true }))
    .toBeVisible()
  expect(api().list).toHaveBeenCalled()
  expect(
    api().list.mock.calls.every(([input]) => !input?.query?.tag_ids?.includes('invalid')),
  ).toBe(true)
  await page.getByRole('combobox', { name: 'Research, Finance', exact: true }).click()
  await page.getByRole('button', { name: 'Manage Tags', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Manage Tags', exact: true })
  await expect.element(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Remove Research', exact: true }).click()
  await expect
    .poll(() => Object.fromEntries(onUrlUpdate.mock.lastCall?.[0].searchParams ?? []))
    .toEqual({ external_tag_ids: finance.id, layout: 'grid' })
  expect(api().deleteTag).toHaveBeenCalledExactlyOnceWith({ params: { tag_id: research.id } })
  expect(api().list.mock.lastCall?.[0]?.query?.tag_ids).toEqual([finance.id])
  expect(api().bind).not.toHaveBeenCalled()
})
