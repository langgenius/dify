import type { ReactFlowInstance } from 'reactflow'
import type { LLMNodeType } from '../nodes/llm/types'
import type { PromptItem } from '../types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { createRef, useImperativeHandle } from 'react'
import { useReactFlow } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TEST_APP_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { Workflow } from '..'
import { collaborationManager } from '../collaboration/core/collaboration-manager'
import DatasetsDetailProvider from '../datasets-detail-store/provider'
import llmNode from '../nodes/llm/default'
import Panel from '../panel'
import { BlockEnum, PromptRole } from '../types'
import { createNode } from './fixtures'
import { renderWorkflowBrowserComponent } from './workflow-browser-test-env'

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflow: {
          comments: { get: () => ({ data: [] }), mentionUsers: { get: () => ({ users: [] }) } },
        },
        workflows: {
          defaultWorkflowBlockConfigs: { byBlockType: { get: () => llmNode.defaultValue } },
          draft: { variables: { get: () => ({ items: [], total: 0 }) } },
        },
      },
    },
    workspaces: {
      current: {
        agentProviders: { get: () => [] },
        defaultModel: { get: () => ({ data: null }) },
        modelProviders: { get: () => ({ data: [] }) },
        models: { modelTypes: { byModelType: { get: () => ({ data: [] }) } } },
      },
    },
  },
})

const system = { id: 's1', role: PromptRole.system, text: 'Instructions' }
const user = { id: 'u1', role: PromptRole.user, text: 'Question' }
const assistant = { id: 'a1', role: PromptRole.assistant, text: 'Answer' }

// boundary: the browser fixture supplies incoming graphs without opening a collaboration socket.
beforeEach(() => {
  vi.spyOn(collaborationManager, 'connect').mockResolvedValue('writer')
})
afterEach(() => vi.restoreAllMocks())

async function editQuestion(prompts: PromptItem[]) {
  const broadcast = vi.spyOn(collaborationManager, 'setNodes')
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  let importGraph: Parameters<typeof collaborationManager.onGraphImport>[0]
  vi.spyOn(collaborationManager, 'onGraphImport').mockImplementation((handler) => {
    importGraph = handler
    return () => {}
  })
  const flow = createRef<ReactFlowInstance<LLMNodeType>>()
  function Graph() {
    const instance = useReactFlow<LLMNodeType>()
    useImperativeHandle(flow, () => instance, [instance])
    return null
  }
  const save = vi.fn<() => LLMNodeType['prompt_template']>()
  const nodes = [
    createNode({
      id: 'llm',
      position: { x: 100, y: 100 },
      data: {
        ...llmNode.defaultValue,
        type: BlockEnum.LLM,
        title: 'Writer',
        model: { provider: 'openai', name: 'gpt-4o', mode: 'chat', completion_params: {} },
        prompt_template: prompts,
      },
    }),
  ]
  await page.viewport(1400, 900)
  const screen = await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <EventEmitterContextProvider>
          <div style={{ width: '100vw', height: '100vh' }}>
            <DatasetsDetailProvider nodes={nodes}>
              <Workflow nodes={nodes} edges={[]} sidePanel={<Panel />} isCollaborationEnabled>
                <Graph />
              </Workflow>
            </DatasetsDetailProvider>
          </div>
        </EventEmitterContextProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow', collaborationEnabled: true },
      hooksStoreProps: { syncWorkflowDraftWhenPageClose: save },
      historyStore: { nodes, edges: [] },
    },
  )
  const { getNode } = flow.current!
  const messages = () => getNode('llm')!.data.prompt_template
  save.mockImplementation(messages)
  await screen.getByText('Writer', { exact: true }).click()
  const panel = screen.getByRole('region', { name: 'Writer workflow.panel.nodePanel' })
  const prompt = panel.getByRole('textbox', { name: /user/i })
  await expect.element(prompt).toHaveTextContent('Question')
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await prompt.fill('Question!')
  await expect.element(prompt).toHaveTextContent('Question!')
  await expect.element(prompt).toHaveFocus()
  expect(messages()).toEqual(prompts)

  broadcast.mockClear()
  const receive = (prompt_template: PromptItem[]) => {
    const node = getNode('llm')!
    const updated = { ...node, data: { ...node.data, prompt_template } }
    importGraph({ nodes: [updated], edges: [], replacementId: null })
  }
  return { screen, messages, receive, save, panel, broadcast }
}

it('saves the focused prompt before reading the graph on page close', async () => {
  const { save } = await editQuestion([system, user])
  window.dispatchEvent(new Event('beforeunload'))
  expect(save).toHaveReturnedWith([system, { ...user, text: 'Question!' }])
})

it('flushes the focused prompt before saving a hidden tab', async () => {
  const { save } = await editQuestion([system, user])
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
  document.dispatchEvent(new Event('visibilitychange'))
  visibility.mockRestore()
  expect(save).toHaveReturnedWith([system, { ...user, text: 'Question!' }])
})

it('flushes the focused prompt before saving on workflow unmount', async () => {
  const { screen, save } = await editQuestion([system, user])
  vi.spyOn(collaborationManager, 'canUseLocalDraftFallback').mockReturnValue(true)
  screen.store.getState().setIsWorkflowDataLoaded(true)
  await screen.unmount()
  expect(save).toHaveReturnedWith([system, { ...user, text: 'Question!' }])
})

it('assigns an ID when editing a message that has none', async () => {
  const { messages } = await editQuestion([system, { role: PromptRole.user, text: 'Question' }])
  vi.advanceTimersByTime(250)
  await expect
    .poll(messages)
    .toEqual([system, { id: expect.any(String), role: PromptRole.user, text: 'Question!' }])
})

it('does not restore a remotely deleted message when the pending editor unmounts', async () => {
  const { messages, receive, panel, broadcast } = await editQuestion([system, user])
  receive([system])
  await expect.element(panel.getByText('Question!')).not.toBeInTheDocument()
  vi.advanceTimersByTime(250)
  expect(broadcast).not.toHaveBeenCalled()
  expect(messages()).toEqual([system])
})

it('leaves a different message at the same position untouched', async () => {
  const { messages, receive, panel, broadcast } = await editQuestion([system, user])
  const replacement = { ...user, id: 'u2', text: 'Replacement' }
  receive([system, replacement])
  await expect
    .element(panel.getByRole('textbox', { name: /user/i }))
    .toHaveTextContent('Replacement')
  vi.advanceTimersByTime(250)
  expect(broadcast).not.toHaveBeenCalled()
  expect(messages()).toEqual([system, replacement])
})

it('applies a pending edit to the original message after a remote reorder', async () => {
  const { messages, receive, panel } = await editQuestion([system, user, assistant])
  receive([system, assistant, user])
  await expect
    .element(panel.getByRole('textbox', { name: /assistant|user/i }).first())
    .toHaveTextContent('Answer')
  await expect.element(panel.getByRole('textbox', { name: /user/i })).toHaveTextContent('Question!')
  vi.advanceTimersByTime(250)
  await expect.poll(messages).toEqual([system, assistant, { ...user, text: 'Question!' }])
})
