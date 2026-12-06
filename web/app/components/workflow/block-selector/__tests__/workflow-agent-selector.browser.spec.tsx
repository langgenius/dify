import type { ExternalAgentListResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { AgentInviteOptionsResponse } from './workflow-agent-selector-browser-fixture'
import { page, userEvent } from 'vite-plus/test/browser'
import { consoleQuery } from '@/service/console'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
} from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import { apiError } from '@/test/fake-api'
import {
  difyAgent,
  fake,
  financeTag,
  mocks,
  researchTag,
  setup,
  supportTag,
} from './workflow-agent-selector-browser-fixture'

// boundary: restore real translations so this fixture's I18nextProvider supplies rendered labels.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

it('filters the active source while sharing the search and avoiding Dify requests on External', async () => {
  const { picker } = await setup()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  await expect
    .element(picker.getByRole('tab', { name: 'All', exact: true }))
    .toHaveAttribute('aria-selected', 'true')
  await expect.element(picker.getByRole('button', { name: /Research Agent/ })).toBeVisible()
  await expect.element(picker.getByRole('button', { name: /Contract Review Agent/ })).toBeVisible()
  const externalTab = picker.getByRole('tab', { name: 'External', exact: true })
  await expect.element(externalTab.getByText('beta', { exact: true })).toBeVisible()
  await expect.element(externalTab).toHaveAccessibleDescription('beta')
  await externalTab.click()
  await expect
    .element(picker.getByRole('button', { name: /Research Agent/ }))
    .not.toBeInTheDocument()
  await expect
    .element(picker.getByRole('button', { name: 'Start from Scratch', exact: true }))
    .not.toBeInTheDocument()
  const requests = mocks.fetchAgents.mock.calls.length
  vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await search.fill('document')
  await expect.element(search).toHaveValue('document')
  await vi.advanceTimersByTimeAsync(300)
  await expect.element(picker.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
  await expect
    .element(picker.getByRole('button', { name: /Contract Review Agent/ }))
    .not.toBeInTheDocument()
  expect(mocks.fetchAgents).toHaveBeenCalledTimes(requests)
  vi.useRealTimers()

  await picker.getByRole('tab', { name: 'Dify', exact: true }).click()
  await expect
    .poll(() => mocks.fetchAgents.mock.calls.at(-1))
    .toEqual([{ query: { app_id: 'workflow-app', limit: 8, page: 1, keyword: 'document' } }])
  await expect.element(search).toHaveValue('document')
  await expect.element(picker.getByText('No matching agents', { exact: true })).toBeVisible()
  await expect.element(picker.getByRole('button', { name: 'Start from Scratch' })).toBeVisible()
  await picker.getByRole('tab', { name: 'All', exact: true }).click()
  await expect.element(picker.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
})

it('loads each source independently on first open and keeps both previous results without skeletons during search', async () => {
  const initialDify = createDeferred<AgentInviteOptionsResponse>()
  const initialExternal = createDeferred<ExternalAgentListResponse>()
  mocks.fetchAgents.mockImplementationOnce(() => initialDify.promise)
  mocks.fetchExternal.mockImplementationOnce(() => initialExternal.promise)
  const { picker } = await setup()
  const loading = picker.getByRole('status', { name: 'Loading', exact: true })
  await expect.element(loading.nth(0)).toBeVisible()
  await expect.element(loading.nth(1)).toBeVisible()
  expect(loading.elements()).toHaveLength(2)
  initialDify.resolve({ data: [difyAgent], has_more: false, limit: 8, page: 1, total: 1 })
  const previousDifyAgent = picker.getByRole('button', { name: /^Research Agent/ })
  await expect.element(previousDifyAgent).toBeVisible()
  expect(loading.elements()).toHaveLength(1)
  initialExternal.resolve({
    items: [createExternalAgentAsset()],
    total: 1,
    enabled_count: 1,
    disabled_count: 0,
    limit: 20,
    page: 1,
  })
  const previousAgent = picker.getByRole('button', { name: /Contract Review Agent/ })
  await expect.element(previousAgent).toBeVisible()
  await expect.element(loading).not.toBeInTheDocument()

  const difyResponse = createDeferred<AgentInviteOptionsResponse>()
  const response = createDeferred<ExternalAgentListResponse>()
  mocks.fetchAgents.mockImplementationOnce(() => difyResponse.promise)
  mocks.fetchExternal.mockImplementationOnce(() => response.promise)
  await picker.getByRole('searchbox', { name: 'Search agents', exact: true }).fill('document')
  await expect
    .poll(() => mocks.fetchAgents.mock.lastCall?.[0])
    .toEqual({ query: { app_id: 'workflow-app', limit: 8, page: 1, keyword: 'document' } })
  await expect
    .poll(() => mocks.fetchExternal.mock.lastCall?.[0])
    .toMatchObject({ query: { page: 1, limit: 20, keyword: 'document' } })
  await expect.element(previousAgent).toBeVisible()
  await expect.element(previousDifyAgent).toBeVisible()
  await expect.element(loading).not.toBeInTheDocument()

  difyResponse.resolve({
    data: [{ ...difyAgent, id: 'dify-agent-2', name: 'Document Research Agent' }],
    has_more: false,
    limit: 8,
    page: 1,
    total: 1,
  })
  response.resolve({
    items: [
      createExternalAgentAsset({
        id: '44444444-4444-4444-8444-444444444444',
        name: 'Document Review Agent',
      }),
    ],
    total: 1,
    enabled_count: 1,
    disabled_count: 0,
    limit: 20,
    page: 1,
  })
  await expect.element(previousAgent).not.toBeInTheDocument()
  await expect.element(previousDifyAgent).not.toBeInTheDocument()
  await expect
    .element(picker.getByRole('button', { name: /Document Research Agent/ }))
    .toBeVisible()
  await expect.element(picker.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
})

it('suppresses initial skeletons after searching across tab remounts and clearing until the picker is reopened', async () => {
  const initialDify = createDeferred<AgentInviteOptionsResponse>()
  const initialExternal = createDeferred<ExternalAgentListResponse>()
  const searchedDify = createDeferred<AgentInviteOptionsResponse>()
  const searchedExternal = createDeferred<ExternalAgentListResponse>()
  mocks.fetchAgents.mockImplementation((input) =>
    input?.query?.keyword ? searchedDify.promise : initialDify.promise,
  )
  mocks.fetchExternal.mockImplementation((input) =>
    input?.query?.keyword ? searchedExternal.promise : initialExternal.promise,
  )
  const { picker, trigger } = await setup()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  const loading = picker.getByRole('status', { name: 'Loading', exact: true })
  await expect.element(loading.nth(1)).toBeVisible()
  await search.fill('unloaded')
  await expect.element(loading).not.toBeInTheDocument()
  await expect.poll(() => mocks.fetchAgents.mock.lastCall?.[0]?.query?.keyword).toBe('unloaded')
  await expect.poll(() => mocks.fetchExternal.mock.lastCall?.[0]?.query?.keyword).toBe('unloaded')
  for (const source of ['Dify', 'External', 'All']) {
    await picker.getByRole('tab', { name: source, exact: true }).click()
    await expect
      .element(picker.getByRole('tab', { name: source, exact: true }))
      .toHaveAttribute('aria-selected', 'true')
    await expect.element(loading).not.toBeInTheDocument()
  }
  await picker.getByRole('button', { name: 'Clear', exact: true }).click()
  await expect.element(search).toHaveValue('')
  await expect.element(loading).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(picker).toBeVisible()
  await expect.element(loading.nth(0)).toBeVisible()
  await expect.element(loading.nth(1)).toBeVisible()
  expect(loading.elements()).toHaveLength(2)
  initialDify.resolve({ data: [difyAgent], has_more: false, limit: 8, page: 1, total: 1 })
  initialExternal.resolve({
    items: [createExternalAgentAsset()],
    total: 1,
    enabled_count: 1,
    disabled_count: 0,
    limit: 20,
    page: 1,
  })
  searchedDify.resolve({ data: [], has_more: false, limit: 8, page: 1, total: 0 })
  searchedExternal.resolve({
    items: [],
    total: 0,
    enabled_count: 0,
    disabled_count: 0,
    limit: 20,
    page: 1,
  })
  await expect.element(loading).not.toBeInTheDocument()
})

it('shows the All search empty state only after both sources return no matches', async () => {
  const { picker } = await setup()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  const difyAgent = picker.getByRole('button', { name: /Research Agent/ })
  const externalAgent = picker.getByRole('button', { name: /Contract Review Agent/ })
  const emptyState = picker
    .getByRole('status')
    .filter({ hasText: /^No (agent yet|matching agents)$/ })
  await expect.element(externalAgent).toBeVisible()

  await search.fill('research')
  await expect.element(externalAgent).not.toBeInTheDocument()
  await expect.element(difyAgent).toBeVisible()
  await expect.element(emptyState).not.toBeInTheDocument()

  const response = createDeferred<ExternalAgentListResponse>()
  mocks.fetchExternal.mockImplementationOnce(() => response.promise)
  await search.fill('unmatched')
  await expect.element(difyAgent).not.toBeInTheDocument()
  await expect.element(emptyState).not.toBeInTheDocument()

  response.resolve({ items: [], total: 0, enabled_count: 0, disabled_count: 0, limit: 20, page: 1 })
  await expect.element(emptyState).toHaveTextContent('No matching agents')
})

it('skips disabled external agents during keyboard selection and closes with the external callback', async () => {
  const { picker, onSelect, onSelectExternal } = await setup()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  const contract = picker.getByRole('button', { name: /Contract Review Agent/ })
  const document = picker.getByRole('button', { name: /Document Review Agent/ })
  await expect.element(picker.getByRole('button', { name: /Invoice Audit Agent/ })).toBeDisabled()
  await userEvent.tab()
  await expect
    .element(picker.getByRole('tabpanel', { name: 'External', exact: true }))
    .toHaveFocus()
  await userEvent.tab()
  await expect.element(contract).toHaveFocus()
  await userEvent.tab()
  await expect.element(document).toHaveFocus()
  await userEvent.tab()
  const manage = picker.getByRole('link', { name: 'Manage in Agents', exact: true })
  await expect.element(manage).toHaveFocus()
  await expect.element(manage).toHaveAttribute('href', '/agents')
  await userEvent.tab({ shift: true })
  await expect.element(document).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect
    .poll(() => onSelectExternal.mock.calls)
    .toEqual([
      [
        expect.objectContaining({
          id: '44444444-4444-4444-8444-444444444444',
          name: 'Document Review Agent',
        }),
      ],
    ])
  expect(onSelect).not.toHaveBeenCalled()
  await expect.element(picker).not.toBeInTheDocument()
})

it('keeps Dify selection and starting from scratch as distinct actions', async () => {
  const { picker, trigger, onSelect, onSelectExternal, onStartFromScratch } = await setup()
  await picker.getByRole('button', { name: /Research Agent/ }).click()
  await expect
    .poll(() => onSelect.mock.calls)
    .toEqual([
      [
        {
          description: difyAgent.description,
          icon: difyAgent.icon,
          icon_background: difyAgent.icon_background,
          icon_type: difyAgent.icon_type,
          id: difyAgent.id,
          name: difyAgent.name,
          role: difyAgent.role,
        },
      ],
    ])
  expect(onSelectExternal).not.toHaveBeenCalled()
  await expect.element(picker).not.toBeInTheDocument()
  await trigger.click()
  await picker.getByRole('button', { name: 'Start from Scratch', exact: true }).click()
  expect(onStartFromScratch).toHaveBeenCalledOnce()
  expect(onSelect).toHaveBeenCalledOnce()
  await expect.element(picker).not.toBeInTheDocument()
})

it('resets the source and search when closing and reopening the picker', async () => {
  const { picker, trigger } = await setup()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await picker.getByRole('searchbox', { name: 'Search agents', exact: true }).fill('contract')
  await expect
    .element(picker.getByRole('button', { name: /Document Review Agent/ }))
    .not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect
    .element(picker.getByRole('searchbox', { name: 'Search agents', exact: true }))
    .toHaveValue('')
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await trigger.click()
  await expect
    .element(picker.getByRole('tab', { name: 'All', exact: true }))
    .toHaveAttribute('aria-selected', 'true')
  await expect
    .element(picker.getByRole('searchbox', { name: 'Search agents', exact: true }))
    .toHaveValue('')
  await expect.element(picker.getByRole('button', { name: /Research Agent/ })).toBeVisible()
  await expect.element(picker.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
})

it('keeps external previews out of snippet selection and omits the workflow app filter', async () => {
  const { picker } = await setup({ kind: 'snippet', snippetId: 'snippet-1' })
  await expect.element(picker.getByRole('tablist')).not.toBeInTheDocument()
  await expect
    .element(picker.getByRole('button', { name: /Contract Review Agent/ }))
    .not.toBeInTheDocument()
  await expect
    .poll(() => mocks.fetchAgents.mock.calls.at(-1))
    .toEqual([{ query: { limit: 8, page: 1 } }])
})

it('keeps the Dify picker usable when the External Agent feature is off', async () => {
  fake.console.externalAgents.capabilities.get.mockImplementationOnce(() =>
    createExternalAgentCapabilities({ enabled: false }),
  )
  const { picker } = await setup()
  await expect.element(picker.getByRole('button', { name: /Research Agent/ })).toBeVisible()
  await expect.element(picker.getByRole('tablist')).not.toBeInTheDocument()
  expect(mocks.fetchExternal).not.toHaveBeenCalled()
})

it('keeps an External Agent list error out of the combined list', async () => {
  mocks.fetchExternal.mockImplementation(() => {
    throw apiError({ status: 403, message: 'External Agents unavailable' })
  })
  const { picker } = await setup()
  await expect.element(picker.getByRole('button', { name: /Research Agent/ })).toBeVisible()
  await expect.poll(() => mocks.fetchExternal.mock.calls.length).toBeGreaterThan(0)
  await expect.element(picker.getByRole('status')).not.toBeInTheDocument()
})

it('loads another server page before selecting an external agent outside the first page', async () => {
  const later = createExternalAgentAsset({
    id: '77777777-7777-4777-8777-777777777777',
    name: 'Later page Agent',
  })
  mocks.fetchExternal.mockImplementation(async (input) => ({
    items: input?.query?.page === 2 ? [later] : [createExternalAgentAsset()],
    total: 2,
    enabled_count: 2,
    disabled_count: 0,
    page: input?.query?.page ?? 1,
    limit: 1,
  }))
  const { picker, onSelectExternal } = await setup()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await picker.getByRole('button', { name: 'Load more agents', exact: true }).click()
  await expect.element(picker.getByRole('button', { name: /Later page Agent/ })).toBeVisible()
  expect(mocks.fetchExternal.mock.lastCall?.[0]).toMatchObject({ query: { page: 2, limit: 20 } })
  await picker.getByRole('button', { name: /Later page Agent/ }).click()
  expect(onSelectExternal).toHaveBeenCalledWith(later)
})

it('keeps the tag popup above Dify results and pages through tagged agents in All', async () => {
  const { picker } = await setup()
  await picker.getByRole('tab', { name: 'Dify', exact: true }).click()
  const candidate = picker.getByRole('button', { name: /Research Agent/ })
  await expect.element(candidate).toBeVisible()
  const tagFilter = picker.getByRole('combobox', { name: 'Tags', exact: true })
  const searchBounds = picker
    .getByRole('searchbox', { name: 'Search agents' })
    .element()
    .getBoundingClientRect()
  const tagBounds = tagFilter.element().getBoundingClientRect()
  const searchCenterY = searchBounds.top + searchBounds.height / 2
  expect(searchCenterY).toBeGreaterThan(tagBounds.top)
  expect(searchCenterY).toBeLessThan(tagBounds.bottom)
  expect(searchBounds.right).toBeLessThanOrEqual(tagBounds.left)
  await tagFilter.click()
  const popup = page.getByRole('dialog', { name: 'Tags', exact: true })
  const option = popup.getByRole('option', { name: 'Research', exact: true })
  await expect.element(option).toBeVisible()
  const start = picker.getByRole('button', { name: 'Start from Scratch' })
  const popupBounds = popup.element().getBoundingClientRect()
  for (const underlyingRow of [candidate, start]) {
    const rowBounds = underlyingRow.element().getBoundingClientRect()
    const left = Math.max(popupBounds.left, rowBounds.left)
    const right = Math.min(popupBounds.right, rowBounds.right)
    const top = Math.max(popupBounds.top, rowBounds.top)
    const bottom = Math.min(popupBounds.bottom, rowBounds.bottom)
    expect(right).toBeGreaterThan(left)
    expect(bottom).toBeGreaterThan(top)
    const frontElement = document.elementFromPoint((left + right) / 2, (top + bottom) / 2)
    expect(popup.element().contains(frontElement)).toBe(true)
  }
  await option.click()
  await userEvent.keyboard('{Escape}')
  await picker.getByRole('tab', { name: 'All', exact: true }).click()
  await expect.element(picker.getByRole('button', { name: /Research match 1/ })).toBeVisible()
  await expect.element(picker.getByRole('button', { name: /Contract Review Agent/ })).toBeVisible()
  expect(mocks.fetchExternal.mock.lastCall?.[0]).toMatchObject({
    query: { page: 1, limit: 20, tag_ids: [researchTag.id] },
  })
  await picker.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect.element(picker.getByRole('button', { name: /Research match 2/ })).toBeVisible()
  expect(mocks.fetchAgents).toHaveBeenLastCalledWith({
    query: { app_id: 'workflow-app', tag_ids: [researchTag.id], page: 2, limit: 8 },
  })
  await picker.getByRole('combobox', { name: 'Research Tags', exact: true }).click()
  await popup.getByRole('option', { name: 'Finance', exact: true }).click()
  await popup.getByRole('option', { name: 'Support', exact: true }).click()
  await userEvent.keyboard('{Escape}')
  const selectedTags = picker.getByRole('combobox', {
    name: 'Research, Finance +1 Tags',
    exact: true,
  })
  await expect.element(selectedTags).toHaveTextContent('Research, Finance+1')
  await expect
    .poll(() => mocks.fetchAgents.mock.calls.at(-1))
    .toEqual([
      {
        query: {
          app_id: 'workflow-app',
          tag_ids: [researchTag.id, financeTag.id, supportTag.id],
          page: 1,
          limit: 8,
        },
      },
    ])
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await expect
    .element(picker.getByRole('button', { name: /Contract Review Agent/ }))
    .not.toBeInTheDocument()
  await expect.element(selectedTags).toBeVisible()
  expect(mocks.fetchExternal.mock.lastCall?.[0]).toMatchObject({
    query: { page: 1, limit: 20, tag_ids: [researchTag.id, financeTag.id, supportTag.id] },
  })
})

it('retains the search when clearing a tag filter', async () => {
  const { picker } = await setup()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  await search.fill('review')
  const contractAgent = picker.getByRole('button', { name: /Contract Review Agent/ })
  await expect.element(contractAgent).toBeVisible()

  await picker.getByRole('combobox', { name: 'Tags', exact: true }).click()
  const finance = page
    .getByRole('dialog', { name: 'Tags' })
    .getByRole('option', { name: 'Finance' })
  await finance.click()
  await expect
    .poll(() => mocks.fetchExternal.mock.lastCall?.[0])
    .toMatchObject({ query: { keyword: 'review', tag_ids: [financeTag.id] } })
  await expect.element(contractAgent).not.toBeInTheDocument()
  await expect.element(picker.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()

  await finance.click()
  await userEvent.keyboard('{Escape}')
  await expect.element(contractAgent).toBeVisible()
  await expect.element(search).toHaveValue('review')
})

it('clears every selected tag from the clear button and returns focus to the tag trigger', async () => {
  const { picker } = await setup()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  await search.fill('review')

  await picker.getByRole('combobox', { name: 'Tags', exact: true }).click()
  await page.getByRole('dialog', { name: 'Tags' }).getByRole('option', { name: 'Finance' }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .poll(() => mocks.fetchExternal.mock.lastCall?.[0])
    .toMatchObject({ query: { keyword: 'review', tag_ids: [financeTag.id] } })

  const selectedTrigger = picker.getByRole('combobox', { name: 'Finance Tags', exact: true })
  await page
    .elementLocator(selectedTrigger.element().parentElement!)
    .getByRole('button', { name: 'Clear', exact: true })
    .click()
  await expect
    .poll(() => mocks.fetchExternal.mock.lastCall?.[0]?.query)
    .not.toHaveProperty('tag_ids')
  expect(mocks.fetchExternal.mock.lastCall?.[0]?.query).toMatchObject({ keyword: 'review' })
  await expect.element(picker.getByRole('combobox', { name: 'Tags', exact: true })).toHaveFocus()
  await expect.element(search).toHaveValue('review')
  await expect.element(picker.getByRole('button', { name: /Contract Review Agent/ })).toBeVisible()
})

it('keeps deleted tag selections pruned across subsequent catalog refreshes and errors', async () => {
  const { picker, queryClient } = await setup()
  await picker.getByRole('combobox', { name: 'Tags', exact: true }).click()
  const popup = page.getByRole('dialog', { name: 'Tags', exact: true })
  await popup.getByRole('option', { name: 'Research', exact: true }).click()
  await popup.getByRole('option', { name: 'Finance', exact: true }).click()
  await userEvent.keyboard('{Escape}')

  const expectLastTags = (tagIds: string[]) =>
    expect
      .poll(() => mocks.fetchAgents.mock.calls.at(-1))
      .toEqual([{ query: { app_id: 'workflow-app', tag_ids: tagIds, page: 1, limit: 8 } }])

  await expectLastTags([researchTag.id, financeTag.id])

  const tagsQueryKey = consoleQuery.tags.get.queryKey({ input: { query: { type: 'agent' } } })
  fake.console.tags.get.mockImplementation(() => [researchTag, supportTag])
  await queryClient.invalidateQueries({ queryKey: tagsQueryKey })
  await expectLastTags([researchTag.id])

  const pendingRefresh = createDeferred<(typeof researchTag)[]>()
  fake.console.tags.get.mockImplementationOnce(() => pendingRefresh.promise)
  const refetch = queryClient.refetchQueries({ queryKey: tagsQueryKey })
  await expect
    .element(picker.getByRole('combobox', { name: 'Research Tags', exact: true }))
    .toBeVisible()
  expect(mocks.fetchAgents.mock.lastCall?.[0]).toEqual({
    query: { app_id: 'workflow-app', tag_ids: [researchTag.id], page: 1, limit: 8 },
  })
  pendingRefresh.reject(apiError({ status: 500, message: 'Tag service unavailable' }))
  await refetch
  await expect
    .element(picker.getByRole('combobox', { name: 'Research Tags', exact: true }))
    .toBeVisible()
  expect(mocks.fetchAgents.mock.lastCall?.[0]).toEqual({
    query: { app_id: 'workflow-app', tag_ids: [researchTag.id], page: 1, limit: 8 },
  })
})
