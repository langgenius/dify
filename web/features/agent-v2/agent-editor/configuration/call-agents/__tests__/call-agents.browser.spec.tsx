import { page, userEvent } from 'vite-plus/test/browser'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createDeferred } from '@/test/deferred'
import { hold, networkError } from '@/test/fake-api'
import { connectExternalAgent } from '../../../__tests__/external-agent-connection'
import {
  candidates,
  deletedAgent,
  deletedAgentName,
  disabledAgentName,
  disconnectedAgent,
  disconnectedAgentName,
  externalAgent,
  publishedAgent,
  publishedAgentRole,
  retryTwiceByKeyboard,
  setup,
  setupCallAgentsApi,
} from './call-agents-fixture'

vi.unmock('react-i18next')

const fake = setupCallAgentsApi()

function useDebounceClock() {
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
}

it('keeps keyboard focus on Retry when loading configured agents fails again', async () => {
  const getReferences = fake.console.agent.byAgentId.composer.callAgents.references.get
  getReferences.mockRejectedValueOnce(networkError())
  await setup(candidates)
  const section = page.getByRole('region', { name: 'Call agents' })
  await retryTwiceByKeyboard(section.getByRole('button', { name: 'Retry' }), hold(getReferences))
  await expect.element(section.getByText(disabledAgentName)).toBeVisible()
  expect(getReferences).toHaveBeenCalledTimes(3)
})

it('keeps keyboard focus on Retry when a filtered agent search fails again', async () => {
  useDebounceClock()
  const { add, picker } = await setup()
  await add.click()
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  const search = fake.console.agent.byAgentId.composer.callAgents.get
  search.mockRejectedValueOnce(networkError())
  await userEvent.keyboard('research')
  await vi.advanceTimersByTimeAsync(300)
  await retryTwiceByKeyboard(picker.getByRole('button', { name: 'Retry' }), hold(search))
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  expect(search).toHaveBeenCalledTimes(4)
})

it('shows initial loading for a new source while another search is retrying', async () => {
  const search = fake.console.agent.byAgentId.composer.callAgents.get
  search.mockRejectedValueOnce(networkError())
  const { add, picker } = await setup()
  await add.click()
  const retry = picker.getByRole('button', { name: 'Retry' })
  const previous = hold(search)
  await retry.click()
  await previous.arrived
  const current = hold(search)
  await picker.getByRole('tab', { name: 'Dify' }).click()
  await current.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(retry).not.toBeInTheDocument()
  previous.reject(networkError())
  current.release()
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
})

it.each(['bottom', 'top'] as const)(
  'focuses search when Add agent opens on the %s',
  async (side) => {
    useDebounceClock()
    await page.viewport(1512, 861)
    const { add, picker } = await setup([], true, side)
    await add.click()
    const search = picker.getByRole('searchbox', { name: 'Search agents' })
    await expect.element(search).toHaveFocus()
    await userEvent.keyboard('zzzz')
    await expect.element(search).toHaveValue('zzzz')
    await vi.advanceTimersByTimeAsync(300)
    await expect
      .poll(
        () =>
          picker.element().getBoundingClientRect().top < add.element().getBoundingClientRect().top,
      )
      .toBe(side === 'top')
    await expect
      .poll(() => fake.console.agent.byAgentId.composer.callAgents.get)
      .toHaveBeenCalledWith({
        params: { agent_id: TEST_AGENT_ID },
        query: { page: 1, limit: 10, keyword: 'zzzz' },
      })
    await userEvent.keyboard('{Escape}')
    await expect.element(search).toHaveValue('')
    await expect.element(search).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    await expect.element(picker).not.toBeInTheDocument()
    await expect.element(add).toHaveFocus()
  },
)

it('leaves Escape to the IME while composing a search opened from the keyboard', async () => {
  useDebounceClock()
  const { add, picker } = await setup()
  add.element().focus()
  await userEvent.keyboard('{Enter}')
  const search = picker.getByRole('searchbox', { name: 'Search agents' })
  await expect.element(search).toHaveFocus()
  const input = search.element()
  input.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  await userEvent.keyboard('ni')
  input.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true }),
  )
  await expect.element(search).toHaveFocus()
  await expect.element(search).toHaveValue('ni')
  input.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: 'ni' }))
  await vi.advanceTimersByTimeAsync(300)
  await expect
    .poll(() => fake.console.agent.byAgentId.composer.callAgents.get)
    .toHaveBeenCalledWith({
      params: { agent_id: TEST_AGENT_ID },
      query: { page: 1, limit: 10, keyword: 'ni' },
    })
})

it.each([
  ['en-US', 'No agents found.'],
  ['zh-Hans', '未找到 Agent。'],
  ['ja-JP', 'エージェントが見つかりません。'],
])('shows the localized empty search message in %s', async (language, message) => {
  useDebounceClock()
  const { add, i18n } = await setup()
  await i18n.changeLanguage(language)
  await add.click()
  const picker = page.getByRole('dialog')
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  fake.console.agent.byAgentId.composer.callAgents.get.mockReturnValueOnce({
    items: [],
    has_more: false,
    can_connect_external: true,
  })
  await userEvent.keyboard('zzzz')
  await vi.advanceTimersByTimeAsync(300)
  await expect.element(picker.getByRole('status')).toHaveTextContent(message)
  await userEvent.keyboard('{Escape}')
  await vi.advanceTimersByTimeAsync(300)
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
})

it('keeps the selected source and search term when loading the next page of agents', async () => {
  useDebounceClock()
  const { add, picker, onAdd } = await setup()
  await add.click()
  await picker.getByRole('tab', { name: 'Dify' }).click()
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  const next = {
    ...publishedAgent,
    target: { ...publishedAgent.target, id: '11111111-1111-4111-8111-111111111114' },
    name: 'Market research',
  }
  const list = fake.console.agent.byAgentId.composer.callAgents.get
  list.mockImplementation(({ query }) => ({
    items: query?.page === 2 ? [next] : [publishedAgent],
    has_more: query?.keyword === 'research' && query.page === 1,
    can_connect_external: true,
  }))
  const search = picker.getByRole('searchbox')
  await search.fill('research')
  await vi.advanceTimersByTimeAsync(300)
  await picker.getByRole('button', { name: 'Load more' }).click()
  await expect.element(picker.getByText(next.name)).toBeVisible()
  expect(list).toHaveBeenLastCalledWith({
    params: { agent_id: TEST_AGENT_ID },
    query: { page: 2, limit: 10, keyword: 'research', kind: 'dify' },
  })
  await expect.element(search).toHaveValue('research')
  await expect
    .element(picker.getByRole('tab', { name: 'Dify' }))
    .toHaveAttribute('aria-selected', 'true')
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  await expect.element(picker.getByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  await picker.getByText(next.name).click()
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(next.target)
})

it('shares a roster read across rows and resolves renamed agents by ID outside its first page', async () => {
  const other = {
    ...publishedAgent,
    name: 'Earlier name',
    target: { ...publishedAgent.target, id: '11111111-1111-4111-8111-111111111114' },
  }
  const { agent } = fake.console
  agent.byAgentId.composer.callAgents.get.mockReturnValue({
    items: [publishedAgent, other],
    has_more: false,
    can_connect_external: false,
  })
  agent.inviteOptions.get.mockReturnValue({
    data: [
      {
        id: publishedAgent.target.id,
        name: 'Renamed research agent',
        role: publishedAgentRole,
        icon_type: 'emoji',
        icon: '🦊',
        description: '',
        agent_kind: 'dify_agent',
        scope: 'roster',
        source: 'workflow',
        status: 'active',
      },
    ],
    has_more: true,
    page: 1,
    limit: 1,
    total: 2,
  })
  const { add, picker } = await setup(candidates)
  await expect.element(page.getByRole('listitem').getByText('🦊')).toBeVisible()
  await add.click()
  await expect.element(picker.getByText('🦊')).toBeVisible()
  await expect.element(picker.getByText('Planning')).toBeVisible()
  expect(agent.inviteOptions.get).toHaveBeenCalledOnce()
  expect(agent.inviteOptions.get.mock.calls[0]?.[0]?.query?.keyword).toBeUndefined()
  expect(agent.byAgentId.get).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: other.target.id },
  })
})

it('centers a name without a role and keeps the External badge below its name', async () => {
  fake.console.agent.inviteOptions.get.mockReturnValueOnce({
    data: [],
    has_more: false,
    page: 1,
    limit: 20,
    total: 0,
  })
  const { add, picker } = await setup()
  await add.click()
  const option = picker.getByRole('button', { name: new RegExp(publishedAgent.name) })
  const name = option.getByText(publishedAgent.name)
  const avatar = option.getByText('🤖')
  const external = picker.getByRole('button', { name: new RegExp(externalAgent.name) })
  const badge = external.getByText('External', { exact: true })
  await expect.element(avatar).toBeVisible()
  await expect.element(badge).toBeVisible()
  const nameRect = name.element().getBoundingClientRect()
  const avatarRect = avatar.element().getBoundingClientRect()
  expect(nameRect.top + nameRect.height / 2).toBeCloseTo(avatarRect.top + avatarRect.height / 2)
  expect(badge.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    external.getByText(externalAgent.name).element().getBoundingClientRect().bottom,
  )
})

it('resolves saved targets independently and passes the selected callable identity to Composer', async () => {
  const { add, picker, onAdd } = await setup(candidates)
  const requests = fake.console.agent.byAgentId.composer.callAgents
  const disabledRow = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  await expect.element(disabledRow.getByText('Disabled', { exact: true })).toBeVisible()
  await expect.element(page.getByText('No agents yet', { exact: true })).not.toBeInTheDocument()
  expect(requests.references.get).toHaveBeenCalledWith({ params: { agent_id: TEST_AGENT_ID } })
  expect(requests.get).not.toHaveBeenCalled()

  await add.click()
  const added = picker.getByRole('button', { name: new RegExp(publishedAgent.name) })
  await expect.element(added).toBeDisabled()
  await expect.element(added.getByText('Added', { exact: true })).toBeVisible()

  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await expect.element(added).not.toBeInTheDocument()
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(disabledRow).toBeVisible()
})

it('hides the role of the hovered row and keeps disabled status visible', async () => {
  await setup(candidates)
  const publishedRow = page.getByRole('listitem').filter({ hasText: publishedAgent.name })
  const role = publishedRow.getByText(publishedAgentRole, { exact: true })
  const disabledRow = page.getByRole('listitem').filter({ hasText: disabledAgentName })

  await expect.element(role).toBeVisible()
  await publishedRow.hover()
  await expect.element(role).not.toBeVisible()

  await disabledRow.hover()
  await expect.element(role).toBeVisible()
  await expect.element(disabledRow.getByText('Disabled', { exact: true })).toBeVisible()
})

it('keeps keyboard focus on Remove while saving and after failure so Enter retries', async () => {
  const { add, onRemove } = await setup(candidates)
  const save = createDeferred<boolean>()
  onRemove.mockReturnValueOnce(save.promise)
  const remove = page.getByRole('button', { name: `Remove ${publishedAgent.name}` })
  const otherRemove = page.getByRole('button', { name: `Remove ${disabledAgentName}` })
  await expect.element(remove).toBeEnabled()
  remove.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect.element(otherRemove).toBeDisabled()
  await expect.element(remove).toHaveFocus()
  await expect.element(remove).toHaveAttribute('aria-busy', 'true')
  await userEvent.keyboard('{Enter}')
  expect(onRemove).toHaveBeenCalledExactlyOnceWith(candidates[0])

  save.resolve(false)
  await expect.element(page.getByRole('alert')).toBeVisible()
  await expect.element(remove).toBeEnabled()
  await expect.element(remove).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(add).toHaveFocus()
  expect(onRemove).toHaveBeenCalledTimes(2)
})

it('replaces disconnected or deleted agents using the same picker as Add agent', async () => {
  const { picker, onAdd, onRemove, onReplace } = await setup([
    ...candidates,
    { agent_id: disconnectedAgent.id, kind: disconnectedAgent.kind },
    { agent_id: deletedAgent.id, kind: deletedAgent.kind },
  ])
  const disabled = page.getByRole('listitem').filter({ hasText: disabledAgentName })
  const disconnected = page.getByRole('listitem').filter({ hasText: disconnectedAgentName })
  const deleted = page.getByRole('listitem').filter({ hasText: deletedAgentName })
  const disconnectedStatus = disconnected.getByText('Not connected', { exact: true })
  const deletedStatus = deleted.getByText('Deleted', { exact: true })

  await expect.element(disconnectedStatus).toBeVisible()
  await expect.element(deletedStatus).toBeVisible()

  await disabled.hover()
  await expect.element(disabled.getByText('Disabled', { exact: true })).toBeVisible()
  await expect
    .element(disabled.getByRole('button', { name: `Remove ${disabledAgentName}` }))
    .toBeVisible()
  await expect
    .element(disabled.getByRole('button', { name: 'Select agent' }))
    .not.toBeInTheDocument()

  await disconnected.hover()
  await expect.element(disconnectedStatus).not.toBeVisible()
  await expect.element(disconnected.getByRole('button', { name: 'Select agent' })).toBeVisible()

  await deleted.hover()
  await expect.element(disconnectedStatus).toBeVisible()
  await expect.element(deletedStatus).not.toBeVisible()
  await deleted.getByRole('button', { name: 'Select agent' }).click()
  const search = picker.getByRole('searchbox', { name: 'Search agents', exact: true })
  await search.click()
  await expect.element(search).toHaveFocus()
  await picker.getByRole('button', { name: new RegExp(externalAgent.name) }).click()
  await expect.element(picker).not.toBeInTheDocument()
  expect(onReplace).toHaveBeenCalledExactlyOnceWith(
    { agent_id: deletedAgent.id, kind: deletedAgent.kind },
    externalAgent.target,
  )
  expect(onAdd).not.toHaveBeenCalled()
  expect(onRemove).not.toHaveBeenCalled()
})

it('keeps Connect visible while switching to External but hides it on Dify', async () => {
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await expect.element(connect).toBeEnabled()
  await picker.getByRole('tab', { name: 'Dify' }).click()
  await expect.element(connect).not.toBeInTheDocument()
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()

  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  await picker.getByRole('tab', { name: 'External' }).click()
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(picker.getByText(publishedAgent.name)).not.toBeInTheDocument()
  await expect.element(connect).toBeVisible()
  await expect.element(connect).toBeDisabled()
  next.resolve({ items: [externalAgent], has_more: false, can_connect_external: true })
  await expect.element(picker.getByText(externalAgent.name)).toBeVisible()
  await expect.element(connect).toBeEnabled()
})

it('keeps Connect visible during an All search until the server withdraws permission', async () => {
  useDebounceClock()
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await expect.element(connect).toBeEnabled()
  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  await userEvent.keyboard('research')
  await vi.advanceTimersByTimeAsync(300)
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(connect).toBeVisible()
  next.resolve({ items: [publishedAgent], has_more: false, can_connect_external: false })
  await expect.element(picker.getByText(publishedAgent.name)).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
})

it('does not infer permission to connect from the workspace capability', async () => {
  const next = hold(fake.console.agent.byAgentId.composer.callAgents.get)
  const { add, picker } = await setup()
  const connect = picker.getByRole('button', { name: 'Connect external agent' })
  await add.click()
  await next.arrived
  await expect.element(picker.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
  next.resolve({ items: [externalAgent], has_more: false, can_connect_external: false })
  await expect.element(picker.getByText(externalAgent.name)).toBeVisible()
  await expect.element(connect).not.toBeInTheDocument()
})

it('adds the new external agent after connecting from Add agent', async () => {
  fake.console.agent.byAgentId.composer.callAgents.get.mockReturnValueOnce({
    items: [publishedAgent],
    has_more: false,
    can_connect_external: true,
  })
  const { add, picker, onAdd, onReplace } = await setup()
  await add.click()
  await connectExternalAgent(picker)
  expect(onAdd).toHaveBeenCalledExactlyOnceWith(externalAgent.target)
  expect(onReplace).not.toHaveBeenCalled()
})

it('replaces only the chosen agent after connecting from Select agent', async () => {
  fake.console.agent.byAgentId.composer.callAgents.get.mockReturnValueOnce({
    items: [publishedAgent],
    has_more: false,
    can_connect_external: true,
  })
  const { picker, onAdd, onReplace } = await setup(candidates)
  const row = page.getByRole('listitem').filter({ hasText: publishedAgent.name })
  await row.hover()
  await row.getByRole('button', { name: 'Select agent', exact: true }).click()
  await connectExternalAgent(picker)
  expect(onReplace).toHaveBeenCalledExactlyOnceWith(candidates[0], externalAgent.target)
  expect(onAdd).not.toHaveBeenCalled()
})

it('opens the connection dialog from the picker and restores its anchor when the dialog closes', async () => {
  const { add, picker } = await setup()
  const section = page.getByRole('region', { name: 'Call agents', exact: true })
  await expect.element(section.getByText('No agents yet', { exact: true })).toBeVisible()
  await expect
    .element(section.getByText('Delegate tasks and use the returned results.', { exact: true }))
    .toBeVisible()
  await add.click()
  await picker.getByRole('button', { name: 'Connect external agent', exact: true }).click()

  const connection = page.getByRole('dialog', { name: 'Connect external agent', exact: true })
  await expect
    .element(connection.getByRole('textbox', { name: 'A2A endpoint', exact: true }))
    .toHaveFocus()
  await expect.element(picker).not.toBeInTheDocument()

  await userEvent.keyboard('{Escape}')
  await expect.element(connection).not.toBeInTheDocument()
  await expect.element(add).toHaveFocus()

  await userEvent.keyboard('{Enter}')
  await expect.element(picker.getByRole('searchbox', { name: 'Search agents' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(add).toHaveFocus()
})
