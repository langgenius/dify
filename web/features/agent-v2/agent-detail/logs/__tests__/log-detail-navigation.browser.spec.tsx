import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, installFakeApi, route } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import { AgentLogsPage } from '../page'
import {
  CONVERSATION_ID,
  createLogMessage,
  createMessageList,
  createTestI18n,
  expectConversationHeader,
  firstCall,
  MESSAGE_ID_1,
  MESSAGE_ID_2,
  MESSAGE_ID_3,
  webappLog,
} from './log-detail-fixtures'

vi.unmock('react-i18next')

// spec: agent-v2-conversation-runtime/locate-an-authorized-target-message
it('opens a bookmarked conversation outside the list and scrolls to its delegated message on the next page', async () => {
  await page.viewport(1100, 720)
  const target = createLogMessage({ id: MESSAGE_ID_2, answer: 'Exact delegated answer' })
  const earlier = createLogMessage({
    id: MESSAGE_ID_1,
    answer: 'Earlier answer',
    query: 'Previous turn. '.repeat(600),
  })
  onTestFinished(
    installFakeApi({
      console: {
        agent: {
          byAgentId: {
            get: () => createAgentFixture({ id: TEST_APP_ID, name: 'Delivery analyst' }),
            logSources: { get: () => ({ data: [], groups: [] }) },
            logs: {
              get: () => ({ data: [], page: 1, limit: 25, total: 0, has_more: false }),
              byConversationId: {
                messages: {
                  get: ({ query, params }) => {
                    if (params.conversation_id !== CONVERSATION_ID)
                      throw apiError({ status: 404, message: 'Missing' })
                    return query?.page === 2
                      ? { ...createMessageList([target]), page: 2, total: 2 }
                      : { ...createMessageList([earlier]), has_more: true, total: 2 }
                  },
                },
              },
              agentCalls: {
                bySourceCallId: {
                  get: ({ params }) => ({
                    target_execution: {
                      agent_id: TEST_AGENT_ID,
                      conversation_id: CONVERSATION_ID,
                      message_id: params.source_call_id,
                      execution_id: TEST_APP_ID,
                      status: 'succeeded',
                    },
                    page: { items: params.source_call_id === MESSAGE_ID_2 ? [firstCall] : [] },
                  }),
                },
              },
            },
            traceRuns: {
              byMessageId: {
                get: ({ params }) => ({
                  source_id: params.message_id,
                  source_kind: 'message',
                  status: 'not_collected',
                }),
              },
            },
          },
        },
      },
    }),
  )
  const i18n = await createTestI18n()
  const { queryClient } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    searchParams: { conversation_id: CONVERSATION_ID, message_id: MESSAGE_ID_2 },
    hasMemory: true,
  })
  const bookmark = (visit: number) => (
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState key={visit}>
        <I18nextProvider i18n={i18n}>
          <AgentLogsPage agentId={TEST_AGENT_ID} />
        </I18nextProvider>
      </UrlState>
    </QueryClientTestProvider>
  )
  const screen = await render(bookmark(1))
  const answer = screen.getByText('Exact delegated answer')
  await expect.element(answer).toBeInViewport({ ratio: 1 })
  await screen.getByRole('button', { name: /Thinking/ }).click()
  await expect.element(screen.getByRole('button', { name: /Delivery analyst/ })).toBeVisible()
  await screen.rerender(bookmark(2))
  await expect.element(answer).toBeInViewport({ ratio: 1 })
  await expect
    .element(screen.getByRole('button', { name: /Thinking/ }))
    .toHaveAttribute('aria-expanded', 'false')
  const dialog = screen.getByRole('dialog', { name: 'Subagent conversation' })
  await expect.element(dialog).toBeVisible()
  // The visible caller follows the sheet's screen-reader title.
  await expect.element(dialog.getByText('Subagent conversation').nth(1)).toBeVisible()
  await screen.getByRole('button', { name: 'Close' }).click()
  await expect.element(answer).not.toBeInTheDocument()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].queryString).toBe('')
})

// spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
it.each(['short', 'long'] as const)(
  'keeps the caller link fully clickable above a %s conversation',
  async (length) => {
    const long = length === 'long'
    await page.viewport(1100, long ? 720 : 505)
    const stock = 'There are 380 units in stock.'
    const earlier = createLogMessage({
      id: MESSAGE_ID_1,
      query: 'Check the remaining stock for PO-2048.',
      answer: long
        ? [
            stock,
            ...Array.from(
              { length: 90 },
              (_, i) => `Warehouse ${i + 1} • ${i < 20 ? 5 : 4} units available`,
            ),
          ].join('\n\n')
        : stock,
    })
    const target = createLogMessage({
      id: MESSAGE_ID_2,
      query: 'Confirm the shipping date for PO-2048.',
      answer: 'The earliest available shipment is in week 7.',
      created_at: 1797821100,
    })
    const parentSources: string[][] = []
    const parentCalls = `/agent/${TEST_APP_ID}/logs/${MESSAGE_ID_3}/messages/${MESSAGE_ID_1}/agent-calls`
    const delegation = { ...firstCall, target_id: TEST_AGENT_ID, call_id: MESSAGE_ID_2 }
    const detailRequests = vi.fn()
    const profileRequests = vi.fn()
    let mismatch = false
    const log = {
      ...webappLog,
      title: 'Shipping availability',
      is_sub_agent: true,
      caller_agent_name: 'Order assistant',
    }
    onTestFinished(
      installFakeApi({
        // The generated response on this branch strips the newer caller_location field.
        routes: [
          // Newer parent log detail fields are not yet in the generated fixture schema.
          route('GET', 'console', parentCalls, ({ url }) => {
            if (!url.searchParams.has('call_id')) return { page: { items: [delegation] } }
            detailRequests(url.searchParams.get('call_id'))
            return {
              detail: {
                ...delegation,
                target_id: mismatch ? TEST_APP_ID : TEST_AGENT_ID,
                target_name: mismatch ? 'Unrelated target' : 'Warehouse analyst',
                target_icon: { icon_type: 'emoji', icon: '📦', icon_background: '#FFEAD5' },
                input: { task: 'Check inventory and shipping for PO-2048.' },
                output: { text: '380 units available for shipment in week 7.' },
              },
            }
          }),
          route(
            'GET',
            'console',
            `/agent/${TEST_AGENT_ID}/logs/agent-calls/:messageId`,
            ({ params }) => ({
              caller_location: {
                surface: 'agent_app',
                agent_id: TEST_APP_ID,
                conversation_id: MESSAGE_ID_3,
                message_id: MESSAGE_ID_1,
                call_id: MESSAGE_ID_2,
              },
              target_execution: {
                agent_id: TEST_AGENT_ID,
                conversation_id: CONVERSATION_ID,
                message_id: params.messageId,
                execution_id: TEST_APP_ID,
                status: 'succeeded',
              },
              page: { items: [] },
            }),
          ),
        ],
        console: {
          agent: {
            byAgentId: {
              get: ({ params }) => {
                if (params.agent_id !== TEST_AGENT_ID)
                  return createAgentFixture({ id: TEST_APP_ID, name: 'Order assistant' })
                profileRequests(params.agent_id)
                throw apiError({ status: 403, message: 'Preview forbidden' })
              },
              logSources: { get: () => ({ data: [], groups: [] }) },
              logs: {
                get: ({ query, params }) => {
                  if (params.agent_id === TEST_APP_ID)
                    return { data: [], page: 1, limit: 25, total: 0, has_more: false }
                  // Long histories also exercise a direct visit with the target absent
                  // from the active filters and on the next page of the minute lookup.
                  const other = {
                    ...log,
                    id: MESSAGE_ID_3,
                    conversation_id: MESSAGE_ID_3,
                    caller_agent_name: 'Other assistant',
                  }
                  const lookup =
                    query?.start === '2026-12-21 02:45' &&
                    query.end === '2026-12-21 02:46' &&
                    query.sources?.[0] === 'webapp'
                  const current = query?.page ?? 1
                  return {
                    data: [!long || (lookup && current === 2) ? log : other],
                    page: current,
                    limit: 25,
                    total: long ? 2 : 1,
                    has_more: long && current === 1,
                  }
                },
                byConversationId: {
                  messages: {
                    get: ({ query, params }) => {
                      if (
                        params.agent_id === TEST_APP_ID &&
                        params.conversation_id === MESSAGE_ID_3
                      ) {
                        parentSources.push(query?.sources ?? [])
                        if (query?.sources?.[0] !== (long ? 'debugger' : 'webapp'))
                          return createMessageList([])
                        if (long && query.page === 1)
                          return {
                            ...createMessageList([
                              createLogMessage({ id: MESSAGE_ID_1, answer: 'Other conversation' }),
                            ]),
                            total: 2,
                            has_more: true,
                          }
                        return {
                          ...createMessageList([
                            createLogMessage({
                              id: MESSAGE_ID_1,
                              conversation_id: MESSAGE_ID_3,
                              query: 'When can you ship PO-2048?',
                              answer: 'We can ship all 380 units in week 7.',
                            }),
                          ]),
                          page: query.page,
                          total: long ? 2 : 1,
                        }
                      }
                      return query?.page === 2
                        ? { ...createMessageList([target]), page: 2, total: 2 }
                        : { ...createMessageList([earlier]), total: 2, has_more: true }
                    },
                  },
                },
              },
              traceRuns: {
                byMessageId: {
                  get: ({ params }) => ({
                    source_id: params.message_id,
                    source_kind: 'message',
                    status: 'not_collected',
                  }),
                },
              },
            },
          },
        },
      }),
    )
    const i18n = await createTestI18n()
    const { wrapper: Providers } = createConsoleQueryWrapper({
      accountProfile: { timezone: 'UTC' },
    })
    const logsPage = (agentId: string, searchParams: string) => {
      const { wrapper: UrlState } = createNuqsTestWrapper({ searchParams })
      return (
        <Providers>
          <UrlState>
            <I18nextProvider i18n={i18n}>
              <AgentLogsPage agentId={agentId} />
            </I18nextProvider>
          </UrlState>
        </Providers>
      )
    }
    const screen = await render(
      logsPage(TEST_AGENT_ID, `?conversation_id=${CONVERSATION_ID}&message_id=${MESSAGE_ID_2}`),
    )
    const caller = screen.getByRole('link', { name: 'Called by Order assistant' })
    const answer = screen.getByText(target.answer)
    await expect.element(answer).toBeInViewport({ ratio: 1 })
    await expect.element(caller).toBeVisible()
    await expectConversationHeader(log.title)
    const link = caller.element()
    const bounds = link.getBoundingClientRect()
    const row = link.parentElement!.getBoundingClientRect()
    expect(bounds.height).toBeGreaterThan(0)
    expect(bounds.top).toBeGreaterThanOrEqual(row.top)
    expect(bounds.bottom).toBeLessThanOrEqual(row.bottom)
    await expect.element(caller).toBeInViewport({ ratio: 1 })
    const before = answer.element().getBoundingClientRect().top
    await userEvent.wheel(answer, { delta: { y: -240 } })
    await expect.poll(() => answer.element().getBoundingClientRect().top > before).toBe(long)
    expect(link.getBoundingClientRect().top).toBe(bounds.top)
    const activate = vi.fn((event: Event) => event.preventDefault())
    link.addEventListener('click', activate, { once: true })
    await caller.click()
    expect(activate).toHaveBeenCalledOnce()
    await expect
      .element(caller)
      .toHaveAttribute(
        'href',
        `/agents/${TEST_APP_ID}/logs?conversation_id=${MESSAGE_ID_3}&message_id=${MESSAGE_ID_1}&surface=agent_app`,
      )
    // Follow the actual link in the test router without navigating away from Vitest.
    const destination = new URL(link.getAttribute('href')!, window.location.href)
    await screen.rerender(logsPage(TEST_APP_ID, destination.search))
    await expect
      .element(screen.getByText('We can ship all 380 units in week 7.'))
      .toBeInViewport({ ratio: 1 })
    expect(parentSources).toEqual(long ? [['webapp'], ['debugger'], ['debugger']] : [['webapp']])
    await expect.element(screen.getByText('Other conversation')).not.toBeInTheDocument()
    await screen.getByRole('button', { name: /Thinking/ }).click()
    const unknown = screen.getByRole('button', { name: /^Agent\b/ })
    await expect.element(unknown).toBeVisible()
    expect(detailRequests).not.toHaveBeenCalled()
    await unknown.click()
    const named = screen.getByRole('button', { name: /Warehouse analyst/ })
    await expect.element(named).toHaveAttribute('aria-expanded', 'true')
    expect(named.element().textContent).toContain('📦')
    await expect
      .element(screen.getByText('380 units available for shipment in week 7.'))
      .toBeVisible()
    await expect
      .element(screen.getByRole('link', { name: 'Open agent logs' }))
      .not.toBeInTheDocument()
    expect(detailRequests).toHaveBeenCalledExactlyOnceWith(MESSAGE_ID_2)
    expect(profileRequests).toHaveBeenCalledExactlyOnceWith(TEST_AGENT_ID)
    await named.click()
    await expect
      .element(screen.getByText('380 units available for shipment in week 7.'))
      .not.toBeInTheDocument()
    mismatch = true
    await named.click()
    await expect.element(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
    await expect.element(unknown).toBeVisible()
    await expect.element(named).not.toBeInTheDocument()
    await expect.element(screen.getByText('Unrelated target')).not.toBeInTheDocument()
  },
)
