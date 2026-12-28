import type { MicrophoneFixture } from '@/test/browser-media'
import axe from 'axe-core'
import { useEffect, useRef, useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createMicrophoneFixture, paintedPixelCount } from '@/test/browser-media'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { act } from '@/test/react-act'
import VoiceInput from '../index'

// The contract requires a UUID app id.
const appId = '8b9c0d1e-2f3a-4b4c-8d5e-6f7a8b9c0d1e'
const fake = setupFakeApi(() => ({
  console: { apps: { byAppId: { audioToText: { post: () => ({ text: 'transcribed text' }) } } } },
}))
const target = { type: 'consoleApp' as const, appId }
const microphones: MicrophoneFixture[] = []
const recorderCloseGates: Array<ReturnType<typeof createDeferred<void>>> = []
let beforeTranscribe: () => Promise<unknown>
let beforeTranscribeCalls = 0

function VoiceInputCaller() {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const restoreFocusAfterCloseRef = useRef(false)
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState('original draft')
  const [error, setError] = useState('')
  const close = () => {
    restoreFocusAfterCloseRef.current = true
    setOpen(false)
  }
  useEffect(() => {
    if (open || !restoreFocusAfterCloseRef.current) return
    restoreFocusAfterCloseRef.current = false
    triggerRef.current?.focus()
  }, [open])
  return (
    <div style={{ minHeight: 80, position: 'relative', width: 420 }}>
      {!open && (
        <button ref={triggerRef} type="button" onClick={() => setOpen(true)}>
          Start voice input
        </button>
      )}
      {open && (
        <VoiceInput
          target={target}
          onBeforeTranscribe={() => beforeTranscribe()}
          onConverted={setDraft}
          onCancel={close}
          onError={() => setError('conversion failed')}
          onStartError={(reason) =>
            setError(
              reason instanceof Error || reason instanceof DOMException
                ? reason.message
                : 'microphone failed',
            )
          }
        />
      )}
      <output aria-label="Draft text">{draft}</output>
      {error && <div role="alert">{error}</div>}
    </div>
  )
}

const addMicrophone = () => {
  const microphone = createMicrophoneFixture()
  microphones.push(microphone)
  return microphone
}

const resumeMicrophones = () => Promise.all(microphones.map(({ resume }) => resume()))

const renderCaller = async () => {
  const screen = await render(<VoiceInputCaller />)
  await screen.getByRole('button', { name: 'Start voice input' }).click()
  await resumeMicrophones()
  return screen
}

const recordingCanvas = () => document.querySelector('canvas') as HTMLCanvasElement

const waitForRecording = async (screen: Awaited<ReturnType<typeof render>>) => {
  await expect.element(screen.getByText('common.voiceInput.speaking')).toBeVisible()
  await expect.poll(() => paintedPixelCount(recordingCanvas())).toBeGreaterThan(0)
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))
}

beforeEach(() => {
  beforeTranscribeCalls = 0
  beforeTranscribe = async () => {
    beforeTranscribeCalls++
  }
  const microphone = addMicrophone()
  // boundary: the test page has no physical microphone; feed the real recorder a native stream.
  vi.spyOn(navigator.mediaDevices, 'getUserMedia').mockResolvedValue(microphone.stream)
})

afterEach(async () => {
  recorderCloseGates.splice(0).forEach(({ resolve }) => resolve())
  await Promise.allSettled(microphones.splice(0).map(({ dispose }) => dispose()))
  vi.restoreAllMocks()
  vi.useRealTimers()
})

it('lets the user cancel while microphone permission is pending', async () => {
  const pendingMicrophone = createDeferred<MediaStream>()
  // boundary: keep the physical microphone permission request pending until the user cancels.
  vi.mocked(navigator.mediaDevices.getUserMedia)
    .mockReset()
    .mockReturnValue(pendingMicrophone.promise)
  const screen = await renderCaller()
  const starting = screen.getByText('common.voiceInput.starting')
  await expect.element(starting).toBeVisible()
  await expect.poll(() => vi.mocked(navigator.mediaDevices.getUserMedia).mock.calls.length).toBe(1)
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()

  await expect.element(starting).not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()
  pendingMicrophone.resolve(microphones[0]!.stream)
  await expect.poll(() => microphones[0]!.track.readyState).toBe('ended')
})

it('releases a late microphone after a public cancel and keeps the reopened session usable', async () => {
  const staleMicrophone = microphones[0]!
  const activeMicrophone = addMicrophone()
  const pendingMicrophone = createDeferred<MediaStream>()
  // boundary: deliver two physical microphone results out of order across public sessions.
  vi.mocked(navigator.mediaDevices.getUserMedia)
    .mockReset()
    .mockReturnValueOnce(pendingMicrophone.promise)
    .mockResolvedValueOnce(activeMicrophone.stream)

  const screen = await renderCaller()
  const starting = screen.getByText('common.voiceInput.starting')
  await expect.element(starting).toBeVisible()
  await expect.poll(() => vi.mocked(navigator.mediaDevices.getUserMedia).mock.calls.length).toBe(1)
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(starting).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Start voice input' }).click()
  await resumeMicrophones()
  await waitForRecording(screen)
  pendingMicrophone.resolve(staleMicrophone.stream)

  await expect.element(screen.getByRole('button', { name: 'common.voiceInput.stop' })).toBeVisible()
  await expect.poll(() => staleMicrophone.track.readyState).toBe('ended')
  expect(activeMicrophone.track.readyState).toBe('live')
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('transcribed text')
})

it('publishes a decodable recorded MP3 through the caller and restores keyboard focus', async () => {
  const screen = await renderCaller()
  const stop = screen.getByRole('button', { name: 'common.voiceInput.stop' })
  await expect.element(stop).toBeVisible()
  await waitForRecording(screen)
  await userEvent.keyboard('{Tab}')
  await expect.element(stop).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('transcribed text')
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toHaveFocus()

  const [input] = fake.console.apps.byAppId.audioToText.post.mock.calls[0]!
  const file = input.body.file
  expect(input.params).toEqual({ app_id: appId })
  expect(file).toBeInstanceOf(File)
  const recordedFile = file as File
  expect(recordedFile.name).toBe('temp.mp3')
  expect(file.type).toBe('audio/mp3')
  expect(file.size).toBeGreaterThan(0)
  const decodingContext = new AudioContext()
  try {
    const decoded = await decodingContext.decodeAudioData(await recordedFile.arrayBuffer())
    expect(decoded.duration).toBeGreaterThan(0)
    expect(decoded.numberOfChannels).toBe(1)
  } finally {
    await decodingContext.close()
  }
})

it('keeps the original draft when cancelled during recorder completion', async () => {
  const microphone = microphones[0]!
  const closeGate = createDeferred()
  const nativeClose = AudioContext.prototype.close
  const recorderCloseStarted = createDeferred()
  recorderCloseGates.push(closeGate)
  // boundary: delay completion of native recorder cleanup while invoking native close immediately.
  vi.spyOn(AudioContext.prototype, 'close').mockImplementation(function (this: AudioContext) {
    const nativeCompletion = nativeClose.call(this)
    if (this === microphone.context) return nativeCompletion
    recorderCloseStarted.resolve()
    return Promise.all([nativeCompletion, closeGate.promise]).then(() => undefined)
  })

  const screen = await renderCaller()
  await waitForRecording(screen)
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await recorderCloseStarted.promise
  expect(microphone.track.readyState).toBe('ended')
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()
  closeGate.resolve()

  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('original draft')
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()
  expect(fake.console.apps.byAppId.audioToText.post).not.toHaveBeenCalled()
})

it('keeps the original draft when cancelled during the caller draft-save callback', async () => {
  const draftSave = createDeferred()
  beforeTranscribe = () => {
    beforeTranscribeCalls++
    return draftSave.promise
  }
  const screen = await renderCaller()
  await waitForRecording(screen)
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect.poll(() => beforeTranscribeCalls).toBe(1)
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()
  draftSave.resolve()
  await draftSave.promise
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))

  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('original draft')
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()
  expect(fake.console.apps.byAppId.audioToText.post).not.toHaveBeenCalled()
})

it('keeps the original draft and aborts HTTP when cancelled during transcription', async () => {
  const response = createDeferred<{ text: string }>()
  // Hold the HTTP response so cancellation can abort it in flight.
  fake.console.apps.byAppId.audioToText.post.mockReturnValueOnce(response.promise)
  const screen = await renderCaller()
  await waitForRecording(screen)
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect.poll(() => fake.console.apps.byAppId.audioToText.post.mock.calls.length).toBe(1)
  const [sent, init] = vi
    .mocked(fetch)
    .mock.calls.find(([input]) =>
      String(input instanceof Request ? input.url : input).includes('/audio-to-text'),
    )!
  const oldRequestSignal = sent instanceof Request ? sent.signal : init?.signal
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()

  const reopenedMicrophone = addMicrophone()
  // boundary: a reopened public session receives a fresh native microphone stream.
  vi.mocked(navigator.mediaDevices.getUserMedia).mockResolvedValueOnce(reopenedMicrophone.stream)
  await screen.getByRole('button', { name: 'Start voice input' }).click()
  await resumeMicrophones()
  await waitForRecording(screen)
  response.resolve({ text: 'late transcript' })
  await response.promise
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))

  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('original draft')
  await expect.element(screen.getByRole('button', { name: 'common.voiceInput.stop' })).toBeVisible()
  expect(oldRequestSignal?.aborted).toBe(true)
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('transcribed text')
})

it('shows a microphone setup failure without replacing the draft', async () => {
  // boundary: emulate a physical microphone permission denial from the browser.
  vi.mocked(navigator.mediaDevices.getUserMedia)
    .mockReset()
    .mockRejectedValueOnce(new DOMException('microphone denied', 'NotAllowedError'))
  const screen = await renderCaller()
  await expect.element(screen.getByRole('alert')).toHaveTextContent('microphone denied')
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('original draft')
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()
})

it('reports a transcription transport failure without replacing the draft', async () => {
  fake.console.apps.byAppId.audioToText.post.mockRejectedValueOnce(
    apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'API failed' }),
  )
  const screen = await renderCaller()
  await waitForRecording(screen)
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByRole('alert')).toHaveTextContent('conversion failed')
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('original draft')
  await expect.element(screen.getByRole('button', { name: 'Start voice input' })).toBeVisible()
})

it('stops at the ten-minute limit and publishes the visible result', async () => {
  // boundary: advance only the duration interval; native animation frames and audio stay real.
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  const response = createDeferred<{ text: string }>()
  // Hold the HTTP response while observing the converting state.
  fake.console.apps.byAppId.audioToText.post.mockReturnValueOnce(response.promise)
  const screen = await renderCaller()
  await waitForRecording(screen)
  await expect.element(screen.getByRole('timer')).toHaveTextContent('00:00')
  await act(() => {
    vi.advanceTimersByTime(595_000)
  })
  await expect.element(screen.getByRole('button', { name: 'common.voiceInput.stop' })).toBeVisible()
  await act(() => {
    vi.advanceTimersByTime(5_000)
  })
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect.poll(() => fake.console.apps.byAppId.audioToText.post.mock.calls.length).toBe(1)
  response.resolve({ text: 'transcribed text' })
  await expect.element(screen.getByLabelText('Draft text')).toHaveTextContent('transcribed text')
})

it('uses dark-mode semantic surfaces and readable timer contrast while recording', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const caller = await render(
    <div className="bg-background-body p-4">
      <VoiceInputCaller />
    </div>,
  )
  await caller.getByRole('button', { name: 'Start voice input' }).click()
  await waitForRecording(caller)

  const timer = caller.getByRole('timer')
  await expect.element(timer).toHaveTextContent('00:00')

  const timerStyle = getComputedStyle(timer.element())
  const innerPanel = timer.element().parentElement!
  const panelStyle = getComputedStyle(innerPanel)
  expect(panelStyle.backgroundColor).not.toBe('rgb(245, 248, 255)')
  expect(timerStyle.color).not.toBe('rgb(107, 114, 128)')

  const contrastResults = await axe.run(caller.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(contrastResults.violations).toEqual([])
})
