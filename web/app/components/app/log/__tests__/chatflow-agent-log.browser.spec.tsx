import type {
  CallLogSummary,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import type { Namespace } from '@/i18n/resources'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { useQueryStates } from 'nuqs'
import { Suspense } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import Chat from '@/app/components/base/chat/chat'
import {
  chatItem,
  renderChatOwner,
} from '@/app/components/base/chat/chat/__tests__/chat-owner-preset'
import { Component as LogsRoute } from '@/app/routes/console/app-detail/logs.route'
import { workflowCallParsers } from '@/features/logs/agent-log-location'
import { loadI18nResource } from '@/i18n/load-resource'
import { getInitOptions } from '@/i18n/settings'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createDeferred } from '@/test/deferred'
import { apiError, networkError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createChatThoughtFixture } from '@/test/fixtures/chat'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { ChatflowAgentLog } from '../chatflow-agent-log'
import { logListHandlers } from './log-list-fixtures'

vi.unmock('react-i18next')
// boundary: the fake API answers every `fetch`, including those for static translation files.
vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

const workflowRunId = '019a0000-0000-7000-8000-000000000002'
const otherRunId = '019a0000-0000-7000-8000-000000000003'
const executionId = '019a0000-0000-7000-8000-000000000004'
const analyst = createAgentFixture({
  id: TEST_AGENT_ID,
  name: 'Delivery analyst',
  icon: '📦',
  icon_type: 'emoji',
})
const call = {
  call_id: '019a0000-0000-7000-8000-000000000005',
  target_id: analyst.id,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:00Z',
  reply_state: 'received',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
} satisfies CallLogSummary
const task = 'Check whether the remaining units can ship within six weeks.'
const result = 'The supplier has scheduled casting for week 7.'
const exchange = {
  ...call,
  input: { task },
  output: { text: result },
  messages: [
    {
      created_at: call.created_at,
      role: 'subagent',
      type: 'progress',
      sequence: 1,
      payload: { text: result },
    },
  ],
} satisfies ConsoleCallLogDetail
const target = {
  agent_id: analyst.id,
  conversation_id: '019a0000-0000-7000-8000-000000000006',
  execution_id: '019a0000-0000-7000-8000-000000000007',
  message_id: call.call_id,
  status: call.status,
}
const answer = chatItem({
  workflow_run_id: workflowRunId,
  content: 'Six-week delivery is not supported.',
  more: { time: '10:00', latency: '18.00', tokens: 80 },
})
const lookup = {
  message_id: 'run:lookup',
  label: 'Inventory lookup',
  status: 'succeeded',
  metadata: { agent_node_version: '2', kind: 'tool' },
  data: {
    tool_call_id: 'lookup',
    tool_name: 'inventory_lookup',
    tool_input: 'PO-2048',
    tool_output: '380 units in stock.',
  },
}
const planner = {
  id: executionId,
  node_id: 'planner',
  node_type: 'agent',
  title: 'Planner',
  execution_metadata: { agent_log: { agent_backend: {}, action_logs: [lookup] } },
}

const fake = setupFakeApi({
  console: {
    agent: { byAgentId: { get: () => analyst } },
    apps: {
      byAppId: {
        ...logListHandlers,
        get: () =>
          createAppDetailFixture({
            id: TEST_APP_ID,
            mode: 'advanced-chat',
            name: 'Support Assistant',
          }),
        chatConversations: {
          ...logListHandlers.chatConversations,
          byConversationId: {
            get: ({ params }) => ({
              id: params.conversation_id,
              from_source: 'api',
              status: 'normal',
              annotated: false,
              message_count: 1,
            }),
          },
        },
        chatMessages: {
          get: ({ query }) => ({
            data: [
              {
                id: '019a0000-0000-7000-8000-000000000010',
                conversation_id: query.conversation_id,
                inputs: {},
                query: 'Can we ship PO-2048 within six weeks?',
                answer: answer.content,
                answer_tokens: 60,
                message_tokens: 20,
                message: [],
                message_files: [],
                agent_thoughts: [],
                feedbacks: [],
                metadata: {},
                from_source: 'api',
                provider_response_latency: 18,
                status: 'normal',
                workflow_run_id: workflowRunId,
                created_at: 1794951000,
              },
            ],
            limit: 10,
            has_more: false,
          }),
        },
        workflowRuns: {
          byRunId: {
            nodeExecutions: {
              get: ({ params }) => ({
                data: params.run_id === workflowRunId ? [planner] : [],
              }),
            },
          },
        },
        workflowAppLogs: {
          byWorkflowRunId: {
            agentCallNodeExecutions: {
              get: ({ params }) => ({
                data:
                  params.workflow_run_id === workflowRunId
                    ? [{ node_execution_id: executionId, node_id: 'planner', title: 'Planner' }]
                    : [],
              }),
            },
            nodeExecutions: {
              byNodeExecutionId: {
                agentCalls: {
                  get: ({ query }) =>
                    query?.call_id
                      ? { detail: { ...exchange, target_execution: target } }
                      : { page: { items: [call] } },
                },
              },
            },
          },
        },
      },
    },
  },
})
const getRunLog = () => fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId

function conversation(item: typeof answer) {
  return (
    <Chat
      chatList={[item]}
      noChatInput
      renderLogAnswer={(message) => <ChatflowAgentLog appId={TEST_APP_ID} item={message} />}
    />
  )
}

async function renderAnswer(item = answer) {
  const screen = await renderChatOwner(conversation(item))
  return {
    screen,
    thinking: page.getByRole('button', { name: 'Thinking · 18s' }),
    agent: page.getByRole('button', { name: /Delivery analyst/ }),
    link: page.getByRole('link', { name: 'Open agent logs' }),
  }
}

// spec: agent-v2-conversation-runtime/read-calls-for-one-published-chatflow-turn
it('opens Thinking from the Chatflow logs route and shows calls for the selected turn', async () => {
  await page.viewport(1260, 690)
  const { NavigationProvider } = createTestNavigation({
    url: `/app/${TEST_APP_ID}/logs`,
    params: { appId: TEST_APP_ID },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  await renderChatOwner(
    <NavigationProvider>
      <UrlState>
        <div className="h-dvh overflow-hidden">
          <LogsRoute />
        </div>
      </UrlState>
    </NavigationProvider>,
  )
  await page
    .getByRole('row', { name: /Conversation 1\b/ })
    .getByRole('button')
    .click()
  const dialog = page.getByRole('dialog')
  await expect.element(dialog.getByText(answer.content)).toBeVisible()
  const thinking = dialog.getByRole('button', { name: /Thinking/ })
  await expect.element(thinking).toBeVisible()
  const tools = fake.console.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get
  expect(tools).not.toHaveBeenCalled()
  await thinking.click()
  await expect.element(dialog.getByRole('button', { name: 'Inventory lookup' })).toBeVisible()
  await dialog.getByRole('button', { name: /Delivery analyst/ }).click()
  await expect.element(dialog.getByText(task)).toBeVisible()
  await expect.element(dialog.getByText(result)).toBeVisible()
  expect(tools).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: TEST_APP_ID, run_id: workflowRunId },
  })
})

it('announces loading once for two nodes and keeps the answer and Thinking trigger visible', async () => {
  getRunLog().agentCallNodeExecutions.get.mockImplementationOnce(() => ({
    data: [
      { node_execution_id: executionId, node_id: 'planner', title: 'Planner' },
      { node_execution_id: otherRunId, node_id: 'auditor', title: 'Auditor' },
    ],
  }))
  const roster = createDeferred()
  const i18n = createInstance()
  await i18n
    .use(
      resourcesToBackend(async (locale: string, namespace: Namespace) => {
        if (namespace === 'agentRoster') await roster.promise
        return loadI18nResource(locale, namespace)
      }),
    )
    .init({ ...getInitOptions([]), lng: 'en-US' })
  await renderChatOwner(
    <I18nextProvider i18n={i18n}>
      <Suspense fallback={<span role="status">Loading conversation</span>}>
        {conversation(answer)}
      </Suspense>
    </I18nextProvider>,
  )
  const thinking = page.getByRole('button', { name: 'Thinking · 18s' })
  await thinking.click()
  try {
    await expect.element(page.getByRole('status')).toBeVisible()
    await expect.element(page.getByText('Loading conversation')).not.toBeInTheDocument()
    await expect.element(thinking).toHaveAttribute('aria-expanded', 'true')
    await expect.element(page.getByText(answer.content)).toBeVisible()
  } finally {
    roster.resolve()
  }
  await expect
    .poll(() => page.getByRole('button', { name: /Delivery analyst/ }).all().length)
    .toBe(2)
  await expect.element(page.getByText(answer.content)).toBeVisible()
})

// spec: agent-v2-workflow-execution/inspect-a-chatflow-answer-with-a-delegated-call
it('expands the recorded tool and delegated task while keeping the final Chatflow answer visible', async () => {
  const calls = getRunLog().nodeExecutions.byNodeExecutionId.agentCalls.get
  const thought = 'I will check stock before answering.'
  const item = { ...answer, agent_thoughts: [createChatThoughtFixture({ thought })] }
  const { thinking, agent, link } = await renderAnswer(item)
  await expect.element(page.getByText(answer.content)).toBeVisible()
  await expect.element(thinking).toHaveAttribute('aria-expanded', 'false')
  await thinking.click()
  await expect.element(page.getByText(thought)).toBeVisible()
  await page.getByRole('button', { name: 'Inventory lookup' }).click()
  await expect.element(page.getByText(lookup.data.tool_output)).toBeVisible()
  await expect.element(agent).toHaveAttribute('aria-expanded', 'false')
  expect(calls).toHaveBeenCalledTimes(1)
  await agent.click()
  await expect.element(page.getByText('Task')).toBeVisible()
  await expect.element(page.getByText(task)).toBeVisible()
  await expect.element(page.getByText(result)).toBeVisible()
  await expect
    .element(link)
    .toHaveAttribute(
      'href',
      `/agents/${analyst.id}/logs?conversation_id=${target.conversation_id}&message_id=${target.message_id}`,
    )
  expect(calls).toHaveBeenLastCalledWith({
    params: { app_id: TEST_APP_ID, workflow_run_id: workflowRunId, node_execution_id: executionId },
    query: expect.objectContaining({ call_id: call.call_id }),
  })
  await thinking.click()
  await expect.element(link).not.toBeInTheDocument()
  await expect.element(page.getByText(answer.content)).toBeVisible()
})

it('still discovers a tools-only turn when the delegated call index is empty', async () => {
  getRunLog().agentCallNodeExecutions.get.mockImplementationOnce(() => ({ data: [] }))
  const { thinking, agent } = await renderAnswer()
  await thinking.click()
  await expect.element(page.getByRole('button', { name: 'Inventory lookup' })).toBeVisible()
  await expect.element(agent).not.toBeInTheDocument()
  expect(getRunLog().nodeExecutions.byNodeExecutionId.agentCalls.get).not.toHaveBeenCalled()
})

it.each(['calls', 'tools', 'both'])(
  'retries only the failed activity indexes for %s without hiding the answer',
  async (failed) => {
    const calls = getRunLog().agentCallNodeExecutions.get
    const tools = fake.console.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get
    if (failed !== 'tools') {
      calls.mockImplementationOnce(() => {
        throw apiError({ status: 503, message: 'Activity unavailable' })
      })
    }
    if (failed !== 'calls') {
      tools.mockImplementationOnce(() => {
        throw networkError()
      })
    }
    const { thinking, agent } = await renderAnswer()
    if (failed === 'tools') await thinking.click()
    const retry = page.getByRole('button', { name: 'Retry' })
    await expect.element(retry).toBeVisible()
    await expect.element(page.getByText(answer.content)).toBeVisible()
    await retry.click()
    await expect.element(retry).not.toBeInTheDocument()
    if (failed !== 'tools') await thinking.click()
    await expect.element(agent).toBeVisible()
    await expect.element(page.getByRole('button', { name: 'Inventory lookup' })).toBeVisible()
    await expect.element(page.getByText(answer.content)).toBeVisible()
    expect(calls).toHaveBeenCalledTimes(failed === 'tools' ? 1 : 2)
    expect(tools).toHaveBeenCalledTimes(failed === 'calls' ? 1 : 2)
  },
)

// spec: agent-v2-workflow-execution/keep-chatflow-answers-readable-without-call-access
// spec: agent-v2-conversation-runtime/keep-target-access-separate
it('shows a recorded handoff without linking to an unauthorized target log', async () => {
  fake.console.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get.mockImplementation(() => {
    throw apiError({ status: 403, message: 'Run details unavailable' })
  })
  const calls = getRunLog().nodeExecutions.byNodeExecutionId.agentCalls.get
  calls.mockImplementation(({ query }) =>
    query?.call_id ? { detail: exchange } : { page: { items: [call] } },
  )
  const { thinking, agent, link } = await renderAnswer()
  await thinking.click()
  await agent.click()
  await expect.element(page.getByText(result)).toBeVisible()
  await expect.element(link).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  await expect.element(page.getByText(answer.content)).toBeVisible()
})

// spec: agent-v2-workflow-execution/keep-chatflow-answers-readable-without-call-access
it('keeps a later answer without recorded activity free of the previous run’s logs', async () => {
  const { screen, thinking, agent } = await renderAnswer()
  await thinking.click()
  await expect.element(agent).toBeVisible()
  const other = chatItem({ id: 'answer-2', workflow_run_id: otherRunId, content: 'No changes.' })
  await screen.rerender(conversation(other))
  await expect.element(page.getByText(other.content)).toBeVisible()
  await expect
    .poll(() => getRunLog().agentCallNodeExecutions.get)
    .toHaveBeenCalledWith({
      params: { app_id: TEST_APP_ID, workflow_run_id: otherRunId },
    })
  await expect.element(page.getByRole('button', { name: /Thinking/ })).not.toBeInTheDocument()
  await expect.element(agent).not.toBeInTheDocument()
})

function OpenCaller() {
  const [location, setLocation] = useQueryStates(workflowCallParsers)
  return (
    <button
      type="button"
      aria-expanded={location.call_id !== null}
      onClick={() =>
        void setLocation({
          workflow_run_id: workflowRunId,
          node_execution_id: executionId,
          call_id: call.call_id,
        })
      }
    >
      Open caller
    </button>
  )
}

// spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
it('opens just the caller exchange and restores focus after its sheet closes', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { NavigationProvider } = createTestNavigation({
    url: `/app/${TEST_APP_ID}/logs`,
    params: { appId: TEST_APP_ID },
  })
  const { wrapper: Location, onUrlUpdate } = createNuqsTestWrapper({ hasMemory: true })
  await renderChatOwner(
    <NavigationProvider>
      <Location>
        <OpenCaller />
        <LogsRoute />
      </Location>
    </NavigationProvider>,
  )
  const opener = page.getByRole('button', { name: 'Open caller' })
  expect(getRunLog().nodeExecutions.byNodeExecutionId.agentCalls.get).not.toHaveBeenCalled()
  await opener.click()
  const dialog = page.getByRole('dialog', { name: 'Subagent calls' })
  await expect.element(dialog).toBeVisible()
  await expect.element(page.getByText(task)).toBeVisible()
  await expect.element(page.getByText(result)).toBeVisible()
  expect(getRunLog().nodeExecutions.byNodeExecutionId.agentCalls.get).toHaveBeenCalledWith({
    params: { app_id: TEST_APP_ID, workflow_run_id: workflowRunId, node_execution_id: executionId },
    query: expect.objectContaining({ call_id: call.call_id, view: 'handoff' }),
  })
  expect(fake.console.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get).not.toHaveBeenCalled()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const exitFrames: string[] = []
  popup.addEventListener('transitionrun', (event) => {
    if (event.target === popup) exitFrames.push(popup.textContent ?? '')
  })
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect.poll(() => popup.isConnected).toBe(false)
  expect(exitFrames).toContainEqual(expect.stringContaining(task))
  await expect.element(opener).toHaveFocus()
  expect(onUrlUpdate.mock.lastCall?.[0].searchParams.toString()).toBe('')
})
