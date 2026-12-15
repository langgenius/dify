import type { LLMNodeType } from '../nodes/llm/types'
import type { PromptItem } from '../types'
import { QueryClientProvider } from '@tanstack/react-query'
import { ReactFlowProvider } from 'reactflow'
import { render } from 'vitest-browser-react'
import { createStore, useStore } from 'zustand'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { createTestQueryClient } from '@/test/query-client'
import { CollaborationEnabledContext } from '../collaboration/context'
import { WorkflowContext } from '../context'
import ConfigPrompt from '../nodes/llm/components/config-prompt'
import useLLMInputManager from '../nodes/llm/hooks/use-llm-input-manager'
import useLLMPromptConfig from '../nodes/llm/hooks/use-llm-prompt-config'
import { createWorkflowStore } from '../store/workflow'
import { BlockEnum, PromptRole } from '../types'

vi.mock('../nodes/_base/hooks/use-available-var-list', () => ({
  default: () => ({ availableVars: [], availableNodesWithParent: [] }),
}))
vi.mock('../hooks/use-workflow-variables', () => ({
  useWorkflowVariableType: () => vi.fn(),
  useWorkflowVariables: vi.fn(),
}))
vi.mock('../nodes/llm/components/prompt-generator-btn', () => ({ default: () => null }))
vi.mock('../nodes/_base/components/editor/code-editor/editor-support-vars', () => ({
  default: () => null,
}))

const system = { id: 's1', role: PromptRole.system, text: 'Instructions' }
const user = { id: 'u1', role: PromptRole.user, text: 'Question' }
const assistant = { id: 'a1', role: PromptRole.assistant, text: 'Answer' }

async function editQuestion(prompts: PromptItem[]) {
  const store = createWorkflowStore({})
  const node = createStore<LLMNodeType>(() => ({
    type: BlockEnum.LLM,
    title: 'Writer',
    desc: '',
    model: { provider: 'openai', name: 'gpt-4o', mode: 'chat', completion_params: {} },
    prompt_template: prompts,
    context: { enabled: false, variable_selector: [] },
    vision: { enabled: false },
  }))
  const broadcast = vi.fn((inputs: LLMNodeType) => node.setState(inputs))
  function Panel() {
    const inputs = useStore(node)
    const { inputRef, setInputs } = useLLMInputManager({
      inputs,
      isChatModel: true,
      doSetInputs: broadcast,
    })
    const config = useLLMPromptConfig({
      inputs,
      inputRef,
      setInputs,
      isChatModel: true,
      isChatMode: false,
    })
    return (
      <ConfigPrompt
        readOnly={false}
        nodeId="llm"
        filterVar={config.filterVar}
        isChatModel
        isChatApp={false}
        payload={inputs.prompt_template}
        onChange={config.handlePromptChange}
        isShowContext={false}
        hasSetBlockStatus={config.hasSetBlockStatus}
        handleAddVariable={config.handleAddVariable}
        modelConfig={inputs.model}
      />
    )
  }

  const panel = await render(
    <QueryClientProvider client={createTestQueryClient()}>
      <WorkflowContext value={store}>
        <CollaborationEnabledContext value>
          <ReactFlowProvider>
            <EventEmitterContextProvider>
              <Panel />
            </EventEmitterContextProvider>
          </ReactFlowProvider>
        </CollaborationEnabledContext>
      </WorkflowContext>
    </QueryClientProvider>,
  )
  const messages = () => node.getState().prompt_template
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

  const receive = (prompt_template: PromptItem[]) => node.setState({ prompt_template })
  return { store, messages, receive, panel, broadcast }
}

it('flushes the focused prompt before reading the draft', async () => {
  const { store, messages } = await editQuestion([system, user])
  store.getState().flushPendingPrompts()
  expect(messages()).toEqual([system, { ...user, text: 'Question!' }])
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
