import { page, userEvent } from 'vite-plus/test/browser'
import { consoleQuery } from '@/service/console'
import { createDeferred } from '@/test/deferred'
import { apiError } from '@/test/fake-api'
import {
  fake,
  financeTag,
  mocks,
  researchTag,
  setup,
  supportTag,
} from './workflow-agent-selector-browser-fixture'

// boundary: restore real translations so this fixture's I18nextProvider supplies rendered labels.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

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
