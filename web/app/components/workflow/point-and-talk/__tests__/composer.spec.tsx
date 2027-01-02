import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ReactFlowProvider } from 'reactflow'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createNode } from '../../__tests__/fixtures'
import { renderWorkflowComponent } from '../../__tests__/workflow-test-env'
import { fullWorkflowAccessControl } from '../../hooks-store/store'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import PointAndTalk from '../index'
import { fake } from './point-and-talk-api'

// boundary: microphone hardware and MP3 encoding are covered in the recorder suite.
vi.mock('@/app/components/base/voice-input/recorder', () => ({
  startVoiceRecorder: vi.fn(async () => ({
    analyser: {
      context: { sampleRate: 48000 },
      fftSize: 2048,
      frequencyBinCount: 1024,
      getByteFrequencyData: (bins: Uint8Array) => bins.fill(0),
    },
    stop: async () => new Blob(['audio']),
    cancel: async () => {},
  })),
}))

function renderPointAndTalk(voiceEnabled: boolean, close = vi.fn()) {
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  seedModelProviderQueries(queryClient)
  return {
    close,
    ...renderWorkflowComponent(
      <ReactFlowProvider>
        <div style={{ width: 900, height: 650, position: 'relative' }}>
          <WorkflowCanvas defaultNodes={nodes} />
          <PointAndTalk voiceEnabled={voiceEnabled} appId={TEST_APP_ID} close={close} />
        </div>
      </ReactFlowProvider>,
      {
        queryClient,
        historyStore: { nodes, edges: [] },
        hooksStoreProps: {
          accessControl: fullWorkflowAccessControl,
          doSyncWorkflowDraft: async () => undefined,
        },
        resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
      },
    ),
  }
}

function openComposerByClick(voiceEnabled: boolean) {
  const picker = screen.getByRole('button', {
    name: voiceEnabled ? 'workflow.pointAndTalk.hint' : 'workflow.pointAndTalk.textHint',
  })
  fireEvent.pointerDown(picker, {
    button: 0,
    isPrimary: true,
    pointerId: 1,
    clientX: 240,
    clientY: 180,
  })
  fireEvent.pointerUp(picker, {
    button: 0,
    isPrimary: true,
    pointerId: 1,
    clientX: 240,
    clientY: 180,
  })
}

async function holdVoiceButton(button: HTMLElement) {
  fireEvent.pointerDown(button, { button: 0, isPrimary: true, pointerId: 2 })
  await waitFor(() => expect(startVoiceRecorder).toHaveBeenCalled())
  await act(async () => {})
  fireEvent.pointerUp(button, { button: 0, isPrimary: true, pointerId: 2 })
}

// spec: workflow-point-and-talk/open-voice-input-in-either-editor
it('shows a chat input box with press-and-hold voice on the right after a single canvas click', async () => {
  const user = userEvent.setup()
  vi.mocked(startVoiceRecorder).mockClear()
  fake.console.apps.byAppId.workflowDictation.post.mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockClear()
  fake.console.apps.byAppId.workflowDictation.post.mockReturnValueOnce({ text: 'Move Search here' })

  const { close } = renderPointAndTalk(true)
  openComposerByClick(true)

  const input = screen.getByRole('textbox', {
    name: 'workflowGenerator.workflowGenerator.instruction',
  })
  const holdVoice = screen.getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' })
  expect(input.compareDocumentPosition(holdVoice) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

  // Shift+Enter inserts a newline in the chat input instead of submitting.
  await user.type(input, 'First line{Shift>}{Enter}{/Shift}Second line')
  expect(input).toHaveValue('First line\nSecond line')
  expect(fake.console.apps.byAppId.workflowFragment.post).not.toHaveBeenCalled()

  // Pressing and holding the right-side voice button dictates and submits on release.
  await holdVoiceButton(holdVoice)
  await waitFor(() => expect(close).toHaveBeenCalledOnce())
  expect(fake.console.apps.byAppId.workflowDictation.post).toHaveBeenCalledOnce()
  expect(fake.console.apps.byAppId.workflowFragment.post).toHaveBeenCalledOnce()
  expect(fake.console.apps.byAppId.workflowFragment.post.mock.calls[0]?.[0].body.instruction).toBe(
    'Move Search here',
  )
})

// spec: workflow-point-and-talk/type-without-speech-recognition
it('hides the voice button on single-click and clarification when no speech model is configured', async () => {
  const user = userEvent.setup()
  fake.console.apps.byAppId.workflowFragment.post.mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
    async function* (): AsyncGenerator<FragmentStreamEventResponse> {
      yield {
        event: 'result',
        provider: 'plugin',
        model: 'demo',
        plan: { operations: [], clarification: 'Which node should move?' },
      }
    },
  )

  renderPointAndTalk(false)
  openComposerByClick(false)

  const input = screen.getByRole('textbox', {
    name: 'workflowGenerator.workflowGenerator.instruction',
  })
  expect(
    screen.queryByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' }),
  ).not.toBeInTheDocument()

  // Standard chat input submits on Enter.
  await user.type(input, 'Move it{Enter}')
  await waitFor(() => expect(screen.getByText('Which node should move?')).toBeInTheDocument())
  expect(
    screen.queryByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' }),
  ).not.toBeInTheDocument()
})

// spec: workflow-point-and-talk/clarify-by-voice-or-text
it('supports press-and-hold voice replies on the right side of the clarification chat input', async () => {
  const user = userEvent.setup()
  vi.mocked(startVoiceRecorder).mockClear()
  fake.console.apps.byAppId.workflowDictation.post.mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
    async function* (): AsyncGenerator<FragmentStreamEventResponse> {
      yield {
        event: 'result',
        provider: 'plugin',
        model: 'demo',
        plan: { operations: [], clarification: 'Which node?' },
      }
    },
  )
  fake.console.apps.byAppId.workflowDictation.post.mockReturnValueOnce({ text: 'Search' })

  const { close } = renderPointAndTalk(true)
  openComposerByClick(true)

  const input = screen.getByRole('textbox')
  await user.type(input, 'Move it{Enter}')
  await waitFor(() => expect(screen.getByText('Which node?')).toBeInTheDocument())

  const replyInput = screen.getByRole('textbox')
  const holdVoice = screen.getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' })
  expect(
    replyInput.compareDocumentPosition(holdVoice) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()

  await holdVoiceButton(holdVoice)
  await waitFor(() => expect(close).toHaveBeenCalledOnce())
  expect(fake.console.apps.byAppId.workflowFragment.post).toHaveBeenCalledTimes(2)
  expect(fake.console.apps.byAppId.workflowFragment.post.mock.calls[1]?.[0].body).toMatchObject({
    instruction: 'Search',
    previous_turns: [{ instruction: 'Move it', clarification: 'Which node?' }],
  })
})
