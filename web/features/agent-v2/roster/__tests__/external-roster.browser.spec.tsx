import type { ExternalAgentListResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { page } from 'vite-plus/test/browser'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
} from '@/test/console/external-agents'
import { apiError, hold } from '@/test/fake-api'
import {
  server,
  renderExternalRoster as setup,
  setupRosterRequests,
} from './external-roster-fixture'

// boundary: assert the user-facing controls with the real roster translations.
vi.unmock('react-i18next')

const requests = setupRosterRequests()
const card = (name: string) => page.getByRole('listitem', { name, exact: true })
const search = () => page.getByRole('searchbox', { name: 'Search agents', exact: true })

it('starts loading the agent list before workspace capabilities finish', async () => {
  const capabilities = hold(requests.capabilities)
  await setup()
  await expect.poll(() => requests.list.mock.calls).toHaveLength(1)
  await expect.element(card('Contract Review Agent')).not.toBeInTheDocument()
  capabilities.resolve(createExternalAgentCapabilities())
  await expect.element(card('Contract Review Agent')).toBeVisible()
})

it('uses status totals from the selected list response without separate count requests', async () => {
  const response: ExternalAgentListResponse = {
    items: [server.assets[0]!],
    enabled_count: 8,
    disabled_count: 1,
    total: 1,
    page: 1,
    limit: 20,
  }
  requests.list.mockResolvedValue(response)
  await setup({ searchParams: '?external_status=disabled' })

  await expect.element(card('Vendor Screening Agent')).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Enabled 8', exact: true })).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Disabled 1', exact: true })).toBeChecked()
  expect(requests.list).toHaveBeenCalledExactlyOnceWith({
    query: {
      page: 1,
      limit: 20,
      enabled: false,
      connected_by_me: false,
      sort_by: 'updated_at',
      sort_order: 'desc',
    },
  })
  expect(requests.references).not.toHaveBeenCalled()
})

it('requests each server sort and keeps external and Dify filters in the URL', async () => {
  const { onUrlUpdate } = await setup({
    searchParams:
      '?external_status=disabled&external_keyword=Vendor&filter=drafts&sort_by=earliest_created',
  })
  await expect.element(card('Vendor Screening Agent')).toBeVisible()
  const sort = page.getByRole('combobox', { name: 'Sort by', exact: true })
  await expect.element(sort).toBeEnabled()

  for (const [label, value, sortBy, sortOrder] of [
    ['Recently created', 'recently_created', 'created_at', 'desc'],
    ['Earliest created', 'earliest_created', 'created_at', 'asc'],
    ['Last modified', 'last_modified', 'updated_at', 'desc'],
  ] as const) {
    await sort.click()
    await page.getByRole('option', { name: label, exact: true }).click()
    await expect.element(sort).toMatchTextContent(label)
    // Returning to the default sort can reuse its already-fetched query result.
    await expect
      .poll(() => requests.list.mock.calls.map(([input]) => input))
      .toContainEqual({
        query: {
          page: 1,
          limit: 20,
          keyword: 'Vendor',
          enabled: false,
          connected_by_me: false,
          sort_by: sortBy,
          sort_order: sortOrder,
        },
      })
    const params = onUrlUpdate.mock.lastCall?.[0].searchParams
    expect(params?.get('external_sort_by')).toBe(value === 'last_modified' ? null : value)
    expect(params?.get('external_status')).toBe('disabled')
    expect(params?.get('external_keyword')).toBe('Vendor')
    expect(params?.get('filter')).toBe('drafts')
    expect(params?.get('sort_by')).toBe('earliest_created')
  }
})

it('clears external filters while preserving sorting and Dify parameters and restoring All focus', async () => {
  const { onUrlUpdate } = await setup({
    searchParams: '?filter=drafts&keyword=keep-dify&layout=grid&external_sort_by=earliest_created',
  })
  await expect.element(card('Contract Review Agent')).toBeVisible()
  const filtered = hold(requests.list)
  await page.getByRole('radio', { name: 'Disabled 1', exact: true }).click()
  await expect.element(page.getByRole('radio', { name: 'Enabled 1', exact: true })).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Disabled 1', exact: true })).toBeChecked()
  await expect.element(card('Contract Review Agent')).toBeVisible()
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()
  filtered.resolve({
    items: [server.assets[0]!],
    enabled_count: 1,
    disabled_count: 1,
    total: 1,
    page: 1,
    limit: 20,
  })
  await expect.element(card('Vendor Screening Agent')).toBeVisible()
  await expect.element(card('Contract Review Agent')).not.toBeInTheDocument()
  await page.getByRole('checkbox', { name: 'Connected by me', exact: true }).click()
  await expect.element(page.getByText('No matching agents', { exact: true })).toBeVisible()
  expect(requests.list).toHaveBeenCalledWith({
    query: {
      page: 1,
      limit: 20,
      enabled: false,
      connected_by_me: true,
      sort_by: 'created_at',
      sort_order: 'asc',
    },
  })
  await search().fill('vendor')
  await expect
    .poll(() =>
      requests.list.mock.calls.some(
        ([input]) => input?.query?.keyword === 'vendor' && input.query.limit === 20,
      ),
    )
    .toBe(true)
  const params = onUrlUpdate.mock.lastCall?.[0].searchParams
  expect(params?.get('external_keyword')).toBe('vendor')
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect.element(card('Contract Review Agent')).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'All', exact: true })).toHaveFocus()
  await expect.element(page.getByRole('radio', { name: 'All', exact: true })).toBeChecked()
  await expect.element(search()).toHaveValue('')
  await expect
    .element(page.getByRole('combobox', { name: 'Sort by', exact: true }))
    .toMatchTextContent('Earliest created')
  const cleared = onUrlUpdate.mock.lastCall?.[0].searchParams
  expect(cleared?.get('filter')).toBe('drafts')
  expect(cleared?.get('keyword')).toBe('keep-dify')
  expect(cleared?.get('layout')).toBe('grid')
  expect(cleared?.get('external_sort_by')).toBe('earliest_created')
  expect(cleared?.has('external_keyword')).toBe(false)
  expect(cleared?.has('external_status')).toBe(false)
  expect(cleared?.has('external_connected_by_me')).toBe(false)
})

it('describes a disabled agent link with its status before its description', async () => {
  await setup()
  await expect
    .element(card('Vendor Screening Agent').getByRole('link'))
    .toHaveAccessibleDescription('Disabled Reviews contracts for risky terms.')
  await expect
    .element(card('Contract Review Agent').getByRole('link'))
    .toHaveAccessibleDescription('Reviews contracts for risky terms.')
})

it('offers list retry without presenting a failed request as empty results', async () => {
  const pending = hold(requests.list)
  await setup()
  await expect.element(page.getByRole('status')).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Enabled 0', exact: true })).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Disabled 0', exact: true })).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Temporary server failure.' }))
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()
  await expect.element(page.getByRole('radio', { name: 'Enabled 0', exact: true })).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Disabled 0', exact: true })).toBeVisible()
  await expect.element(page.getByText('No agent yet', { exact: true })).not.toBeInTheDocument()
  const alert = page.getByRole('alert')
  await expect.element(alert).toBeVisible()
  await alert.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect.element(card('Contract Review Agent')).toBeVisible()
  await expect.element(alert).not.toBeInTheDocument()
})

it('explains a dataset operator’s roster denial without offering retry', async () => {
  requests.list.mockRejectedValue(
    apiError({ status: 403, code: 'forbidden', message: 'Workspace membership is required.' }),
  )
  await setup({ role: 'dataset_operator' })

  const alert = page.getByRole('alert')
  await expect
    .element(alert)
    .toHaveTextContent('Your workspace role does not allow viewing External Agents.')
  await expect
    .element(page.getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(page.getByText('No agent yet', { exact: true })).not.toBeInTheDocument()
})

it('hides previously loaded agents when a later page is forbidden', async () => {
  requests.list
    .mockResolvedValueOnce({
      items: [server.assets[0]!],
      page: 1,
      limit: 20,
      total: 21,
      enabled_count: 20,
      disabled_count: 1,
    })
    .mockRejectedValue(apiError({ status: 403, code: 'forbidden', message: 'Permission denied.' }))
  await setup()

  await expect.element(card('Vendor Screening Agent')).toBeVisible()
  const loadMore = page.getByRole('button', { name: 'Load more', exact: true })
  await loadMore.click()
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('Your workspace role does not allow viewing External Agents.')
  await expect.element(card('Vendor Screening Agent')).not.toBeInTheDocument()
  await expect.element(loadMore).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
})

it('does not offer retry for an invalid roster request', async () => {
  requests.list.mockRejectedValue(apiError({ status: 422, message: 'Invalid list request.' }))
  await setup()

  await expect.element(page.getByRole('alert')).toHaveTextContent('Something went wrong')
  await expect
    .element(page.getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
})

it('appends actual server pages in returned order and resets pagination on a new filter', async () => {
  server.assets = Array.from({ length: 21 }, (_, index) =>
    createExternalAgentAsset({
      id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
      name: `Server order ${index}`,
      created_at: index === 20 ? '2026-11-12T12:00:00Z' : '2026-11-01T12:00:00Z',
    }),
  )
  await setup({ searchParams: '?external_sort_by=recently_created' })
  await expect.element(card('Server order 0')).toBeVisible()
  await page.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect.element(card('Server order 20')).toBeInTheDocument()
  expect(
    page
      .getByRole('heading', { level: 2 })
      .elements()
      .map((heading) => heading.textContent),
  ).toEqual(server.assets.map((asset) => asset.name))
  expect(requests.list).toHaveBeenCalledWith({
    query: {
      page: 2,
      limit: 20,
      connected_by_me: false,
      sort_by: 'created_at',
      sort_order: 'desc',
    },
  })
  await page.getByRole('radio', { name: 'Enabled 21', exact: true }).click()
  await expect
    .poll(() =>
      requests.list.mock.calls.some(
        ([input]) =>
          input?.query?.page === 1 && input.query.limit === 20 && input.query.enabled === true,
      ),
    )
    .toBe(true)
  await expect.element(card('Server order 20')).not.toBeInTheDocument()
})

it('loads only the active roster and removes outgoing filters from the URL on tab changes', async () => {
  const { onUrlUpdate } = await setup({
    deploymentEdition: 'ENTERPRISE',
    locale: 'ja-JP',
    pageOwner: true,
    searchParams:
      '?agent_type=external&external_keyword=Contract&external_status=enabled' +
      '&external_connected_by_me=true&external_sort_by=earliest_created' +
      '&keyword=internal&filter=drafts&created_by_me=true&sort_by=earliest_created&utm_source=blog',
  })
  await expect.element(card('Contract Review Agent')).toBeVisible()
  expect(requests.difyList).not.toHaveBeenCalled()
  const urlParams = () => Object.fromEntries(onUrlUpdate.mock.lastCall?.[0].searchParams ?? [])
  await expect
    .element(page.getByRole('link', { name: 'Learn more about external agents' }))
    .toHaveAttribute(
      'href',
      'https://enterprise-docs.dify.ai/ja/use/build/new-agent/external-agents#before-you-connect',
    )

  await page.getByRole('tab', { name: 'Dify agents', exact: true }).click()
  await expect.poll(urlParams).toEqual({
    keyword: 'internal',
    filter: 'drafts',
    created_by_me: 'true',
    sort_by: 'earliest_created',
    utm_source: 'blog',
  })
  await expect
    .element(page.getByRole('link', { name: 'Learn more about Agent' }))
    .toHaveAttribute('href', 'https://enterprise-docs.dify.ai/ja/use/build/new-agent/overview')
  await expect.poll(() => requests.difyList.mock.calls).toHaveLength(1)
  expect(requests.difyList).toHaveBeenCalledWith({
    query: {
      limit: 30,
      page: 1,
      name: 'internal',
      is_created_by_me: true,
      mode: 'all',
      openapi_visible: false,
      publication_status: 'drafts',
      sort_by: 'earliest_created',
    },
  })

  await page.getByRole('tab', { name: /^External agents beta$/i }).click()
  await expect.poll(urlParams).toEqual({ agent_type: 'external', utm_source: 'blog' })
  await expect.element(card('Vendor Screening Agent')).toBeVisible()
})
