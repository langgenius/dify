import type { ReactNode } from 'react'
import type { FileUpload } from '@/app/components/base/features/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { VoiceRecorder } from '@/app/components/base/voice-input/recorder'
import {
  act,
  fireEvent,
  render as rtlRenderWithoutRouter,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { uploadPublicFile } from '@/app/components/base/file-uploader/public-upload'
import { transcribeAudio } from '@/app/components/base/voice-input/api'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { InputVarType, SupportUploadFileTypes } from '@/app/components/workflow/types'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { TransferMethod } from '@/types/app'
import ChatInputArea from '../index'

const navigation = createTestNavigation({
  url: '/chat/test-token',
  params: { token: 'test-token' },
})
const rtlRender = createRouterTestRenderer(rtlRenderWithoutRouter, navigation)

const render = (ui: ReactNode) => {
  const { wrapper: ConsoleWrapper } = createConsoleQueryWrapper()
  return rtlRender(ui, {
    wrapper: ({ children }) => (
      <ConsoleWrapper>
        <FeaturesProvider>{children}</FeaturesProvider>
      </ConsoleWrapper>
    ),
  })
}

// ---------------------------------------------------------------------------
// External dependency mocks
// ---------------------------------------------------------------------------

const recorderStop = vi.fn<() => Promise<Blob>>()
const recorderCancel = vi.fn<() => Promise<void>>()
const recorder: VoiceRecorder = {
  analyser: {
    frequencyBinCount: 8,
    getByteFrequencyData: vi.fn(),
  } as unknown as AnalyserNode,
  stop: recorderStop,
  cancel: recorderCancel,
}

vi.mock('@/app/components/base/voice-input/recorder', () => ({
  startVoiceRecorder: vi.fn(),
}))

vi.mock('@/app/components/base/voice-input/api', () => ({ transcribeAudio: vi.fn() }))

// boundary: the public WebApp upload request.
vi.mock('@/app/components/base/file-uploader/public-upload', () => ({
  uploadPublicFile: vi.fn(),
}))

const { initialFiles, mockNotify } = vi.hoisted(() => ({
  initialFiles: { value: [] as FileEntity[] },
  mockNotify: vi.fn(),
}))

// Seed the real store at the provider boundary; preserve its subscription and reset behavior.
vi.mock('@/app/components/base/file-uploader/provider', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('@/app/components/base/file-uploader/provider')>()
  return {
    ...actual,
    FileContextProvider: ({ children }: { children: ReactNode }) => (
      <actual.FileContextProvider value={initialFiles.value}>{children}</actual.FileContextProvider>
    ),
  }
})

// ---------------------------------------------------------------------------
// Toast context
// ---------------------------------------------------------------------------
vi.mock('@/app/notifications', () => ({
  default: {
    notify: (args: unknown) => mockNotify(args),
  },
  toast: {
    success: (message: string) => mockNotify({ type: 'success', message }),
    error: (message: string) => mockNotify({ type: 'error', message }),
    warning: (message: string) => mockNotify({ type: 'warning', message }),
    info: (message: string) => mockNotify({ type: 'info', message }),
  },
}))

// ---------------------------------------------------------------------------
// Shared fixture
// ---------------------------------------------------------------------------
const mockVisionConfig: FileUpload = {
  enabled: true,
  fileUploadConfig: createFileUploadConfigFixture({
    image_file_size_limit: 10,
    file_size_limit: 10,
    audio_file_size_limit: 10,
    video_file_size_limit: 10,
    workflow_file_upload_limit: 10,
    batch_count_limit: 0,
    image_file_batch_limit: 0,
    single_chunk_attachment_limit: 0,
    attachment_image_file_size_limit: 0,
    file_upload_limit: 0,
  }),
  allowed_file_types: [],
  allowed_file_extensions: [],
  number_limits: 3,
  allowed_file_upload_methods: [TransferMethod.local_file, TransferMethod.remote_url],
  image: {
    enabled: true,
    number_limits: 3,
    transfer_methods: [TransferMethod.local_file, TransferMethod.remote_url],
  },
}

const speechToTextTarget = {
  type: 'consoleApp' as const,
  appId: 'app-123',
}

const makeFile = (overrides: Partial<FileEntity> = {}): FileEntity =>
  ({
    id: 'file-1',
    name: 'photo.png',
    type: 'image/png',
    size: 1024,
    progress: 100,
    transferMethod: TransferMethod.local_file,
    uploadedId: 'uploaded-ok',
    ...overrides,
  }) as FileEntity

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
const getTextarea = () =>
  screen.queryByPlaceholderText<HTMLTextAreaElement>(/inputPlaceholder/i) ||
  screen.queryByPlaceholderText<HTMLTextAreaElement>(/inputDisabledPlaceholder/i)

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------
describe('ChatInputArea', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.stubGlobal(
      'requestAnimationFrame',
      vi.fn(() => 1),
    )
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
    vi.stubGlobal('devicePixelRatio', 1)
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      scale: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      rect: vi.fn(),
      fill: vi.fn(),
      closePath: vi.fn(),
      clearRect: vi.fn(),
      roundRect: vi.fn(),
    } as unknown as CanvasRenderingContext2D)
    vi.spyOn(HTMLCanvasElement.prototype, 'getBoundingClientRect').mockReturnValue(
      new DOMRect(0, 0, 100, 50),
    )
    vi.mocked(startVoiceRecorder).mockResolvedValue(recorder)
    recorderStop.mockResolvedValue(new Blob(['mp3-data'], { type: 'audio/mp3' }))
    recorderCancel.mockResolvedValue()
    vi.mocked(transcribeAudio).mockResolvedValue({ text: 'Converted voice text' })
    initialFiles.value = []
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  // -------------------------------------------------------------------------
  describe('Rendering', () => {
    it('should include botName in placeholder text if provided', () => {
      render(<ChatInputArea visionConfig={mockVisionConfig} botName="TestBot" />)
      // The i18n pattern shows interpolation: namespace.key:{"botName":"TestBot"}
      expect(getTextarea()!).toHaveAttribute('placeholder', expect.stringContaining('TestBot'))
    })

    it('keeps the accessible name for the input after typing', async () => {
      const user = userEvent.setup()
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          customPlaceholder="Describe your agent"
          inputLabel="Describe your agent"
        />,
      )

      const input = screen.getByRole('textbox', { name: 'Describe your agent' })
      await user.type(input, 'A research assistant')

      expect(input).toHaveValue('A research assistant')
      expect(input).toHaveAccessibleName('Describe your agent')
    })

    it('should fall back to the readonly placeholder when readonly has a custom placeholder', () => {
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          customPlaceholder="Ask the assistant"
          readonly
        />,
      )
      expect(screen.getByPlaceholderText(/inputDisabledPlaceholder/i)).toBeInTheDocument()
    })

    it('should fall back to the default placeholder when custom placeholder is blank', () => {
      render(<ChatInputArea visionConfig={mockVisionConfig} customPlaceholder="   " />)
      expect(getTextarea()!).toBeInTheDocument()
    })

    it('should render a custom send button label when provided', () => {
      render(<ChatInputArea visionConfig={mockVisionConfig} sendButtonLabel="Start build" />)
      expect(screen.getByRole('button', { name: 'Start build' })).toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: 'common.operation.send' }),
      ).not.toBeInTheDocument()
    })

    it('should render the send button loading state when provided', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          onSend={onSend}
          sendButtonLabel="Start build"
          sendButtonLoading
        />,
      )

      await user.type(getTextarea()!, 'Build an agent')
      const startBuildButton = screen.getByRole('button', { name: 'Start build' })

      expect(startBuildButton).toHaveAttribute('aria-disabled', 'true')
      await user.click(startBuildButton)
      expect(onSend).not.toHaveBeenCalled()
    })
  })

  // -------------------------------------------------------------------------
  describe('User Interaction', () => {
    it('should move the next draft to the assigned conversation without resetting the composer', async () => {
      const user = userEvent.setup({ delay: null })
      const newDraftKey = 'chat-input-draft-new-conversation'
      const assignedDraftKey = 'chat-input-draft-assigned-conversation'
      sessionStorage.removeItem(newDraftKey)
      sessionStorage.removeItem(assignedDraftKey)

      const view = render(<ChatInputArea visionConfig={mockVisionConfig} draftKey={newDraftKey} />)
      await user.type(getTextarea()!, 'The next message')

      view.rerender(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={assignedDraftKey} migrateDraft />,
      )

      expect(getTextarea()!).toHaveValue('The next message')
      expect(sessionStorage.getItem(newDraftKey)).toBeNull()
      expect(sessionStorage.getItem(assignedDraftKey)).toBe('The next message')
      view.unmount()
      sessionStorage.removeItem(assignedDraftKey)
    })

    it('should restore a different draft when the composer starts another conversation', async () => {
      const user = userEvent.setup({ delay: null })
      const firstDraftKey = 'chat-input-draft-before-switch'
      const secondDraftKey = 'chat-input-draft-after-switch'
      sessionStorage.setItem(secondDraftKey, 'Other conversation draft')
      const view = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={firstDraftKey} />,
      )
      await user.type(getTextarea()!, 'Keep the first message')

      view.rerender(<ChatInputArea visionConfig={mockVisionConfig} draftKey={secondDraftKey} />)

      expect(getTextarea()!).toHaveValue('Other conversation draft')
      expect(sessionStorage.getItem(firstDraftKey)).toBe('Keep the first message')
      view.unmount()
      sessionStorage.removeItem(firstDraftKey)
      sessionStorage.removeItem(secondDraftKey)
    })

    it('should restore an unsent draft after the composer remounts', async () => {
      const draftKey = 'chat-input-draft-persistence'
      const user = userEvent.setup({ delay: null })
      sessionStorage.removeItem(draftKey)

      const view = render(<ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} />)
      await user.type(getTextarea()!, 'Keep this draft')
      view.unmount()

      const restoredView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} />,
      )
      expect(getTextarea()!).toHaveValue('Keep this draft')

      restoredView.unmount()
      sessionStorage.removeItem(draftKey)
    })

    it('should persist the latest draft after typing settles or the page is hidden', () => {
      const draftKey = 'chat-input-draft-pagehide'
      sessionStorage.removeItem(draftKey)
      vi.useFakeTimers()

      try {
        const view = render(<ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} />)
        const textarea = getTextarea()!

        fireEvent.change(textarea, { target: { value: 'First draft' } })
        act(() => vi.advanceTimersByTime(299))
        expect(sessionStorage.getItem(draftKey)).toBeNull()

        fireEvent.change(textarea, { target: { value: 'Settled draft' } })
        act(() => vi.advanceTimersByTime(299))
        expect(sessionStorage.getItem(draftKey)).toBeNull()
        act(() => vi.advanceTimersByTime(1))
        expect(sessionStorage.getItem(draftKey)).toBe('Settled draft')

        fireEvent.change(textarea, { target: { value: 'Latest draft' } })
        window.dispatchEvent(new Event('pagehide'))
        expect(sessionStorage.getItem(draftKey)).toBe('Latest draft')
        act(() => vi.advanceTimersByTime(300))
        expect(sessionStorage.getItem(draftKey)).toBe('Latest draft')

        view.unmount()
      } finally {
        sessionStorage.removeItem(draftKey)
        vi.useRealTimers()
      }
    })

    it('should keep drafts isolated between conversations', async () => {
      const user = userEvent.setup({ delay: null })
      const firstDraftKey = 'chat-input-draft-conversation-a'
      const secondDraftKey = 'chat-input-draft-conversation-b'
      sessionStorage.removeItem(firstDraftKey)
      sessionStorage.removeItem(secondDraftKey)

      const firstView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={firstDraftKey} />,
      )
      await user.type(getTextarea()!, 'Draft for conversation A')
      firstView.unmount()

      const secondView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={secondDraftKey} />,
      )
      await user.type(getTextarea()!, 'Draft for conversation B')
      secondView.unmount()

      const restoredFirstView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={firstDraftKey} />,
      )
      expect(getTextarea()!).toHaveValue('Draft for conversation A')
      restoredFirstView.unmount()

      const restoredSecondView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={secondDraftKey} />,
      )
      expect(getTextarea()!).toHaveValue('Draft for conversation B')
      restoredSecondView.unmount()

      sessionStorage.removeItem(firstDraftKey)
      sessionStorage.removeItem(secondDraftKey)
    })

    it('should keep a draft when an asynchronous send is rejected', async () => {
      const draftKey = 'chat-input-draft-rejected-send'
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn().mockResolvedValue(false)
      sessionStorage.removeItem(draftKey)

      const view = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} onSend={onSend} />,
      )
      await user.type(getTextarea()!, 'Retry this draft')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))
      await waitFor(() => expect(onSend).toHaveBeenCalled())
      view.unmount()

      const restoredView = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} />,
      )
      expect(getTextarea()!).toHaveValue('Retry this draft')

      restoredView.unmount()
      sessionStorage.removeItem(draftKey)
    })

    it('should clear the persisted draft after a message is accepted', async () => {
      const draftKey = 'chat-input-draft-cleared-after-send'
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      sessionStorage.setItem(draftKey, 'Send this draft')

      const view = render(
        <ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} onSend={onSend} />,
      )
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))
      expect(onSend).toHaveBeenCalledWith('Send this draft', [])
      view.unmount()

      render(<ChatInputArea visionConfig={mockVisionConfig} draftKey={draftKey} />)
      expect(getTextarea()!).toHaveValue('')

      sessionStorage.removeItem(draftKey)
    })

    it('disables the entire composer while preserving its draft and attachment actions for reactivation', async () => {
      const user = userEvent.setup()
      const onSend = vi.fn()
      initialFiles.value = [
        makeFile({
          supportFileType: SupportUploadFileTypes.image,
          progress: -1,
          base64Url: 'data:image/png;base64,abc',
        }),
        makeFile({
          id: 'report',
          name: 'report.pdf',
          type: 'application/pdf',
          supportFileType: SupportUploadFileTypes.document,
        }),
      ]
      const props = {
        visionConfig: mockVisionConfig,
        speechToTextConfig: { enabled: true },
        speechToTextTarget,
        onSend,
      }
      const { rerender } = render(<ChatInputArea {...props} />)
      await user.type(getTextarea()!, 'Keep this draft')

      rerender(
        <ChatInputArea
          {...props}
          disabled
          customPlaceholder="Sign in and connect services to get started"
        />,
      )

      const textarea = screen.getByRole('textbox')
      expect(textarea).toBeDisabled()
      expect(textarea).toHaveValue('Keep this draft')
      expect(textarea).toHaveAttribute('placeholder', 'Sign in and connect services to get started')
      for (const button of screen.getAllByRole('button')) expect(button).toBeDisabled()
      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))
      expect(onSend).not.toHaveBeenCalled()
      expect(startVoiceRecorder).not.toHaveBeenCalled()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

      rerender(<ChatInputArea {...props} />)
      expect(textarea).toBeEnabled()
      expect(textarea).toHaveValue('Keep this draft')
      for (const button of screen.getAllByRole('button')) expect(button).toBeEnabled()
    })

    it('keeps upload and voice available when only sending is unavailable for an empty query', () => {
      render(
        <ChatInputArea visionConfig={mockVisionConfig} speechToTextTarget={speechToTextTarget} />,
      )

      expect(screen.getByRole('button', { name: 'common.operation.send' })).toBeDisabled()
      expect(screen.getByRole('button', { name: 'common.voiceInput.start' })).toBeEnabled()
      expect(
        screen.getByRole('button', { name: 'common.fileUploader.uploadFromComputer' }),
      ).toBeEnabled()
    })

    it('cancels active voice input when disabled without restarting it when editing becomes available again', async () => {
      const user = userEvent.setup()
      const props = { visionConfig: mockVisionConfig, speechToTextTarget }
      const { rerender } = render(<ChatInputArea {...props} />)
      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await screen.findByRole('button', { name: 'common.voiceInput.stop' })

      rerender(<ChatInputArea {...props} disabled />)
      await waitFor(() => expect(recorderCancel).toHaveBeenCalledOnce())
      expect(
        screen.queryByRole('button', { name: 'common.voiceInput.stop' }),
      ).not.toBeInTheDocument()

      rerender(<ChatInputArea {...props} />)
      expect(screen.getByRole('button', { name: 'common.voiceInput.start' })).toBeEnabled()
      expect(startVoiceRecorder).toHaveBeenCalledOnce()
    })

    it('should clear the textarea after a message is sent', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'Hello world')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      expect(onSend).toHaveBeenCalled()
      expect(textarea).toHaveValue('')
    })

    it('should keep the textarea when async send is rejected by the owner', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn().mockResolvedValue(false)
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'Keep this message')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      await waitFor(() => expect(onSend).toHaveBeenCalled())
      expect(textarea).toHaveValue('Keep this message')
    })

    it('should keep the textarea when async send fails', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn().mockRejectedValue(new Error('send failed'))
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'Retry this message')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      await waitFor(() => expect(onSend).toHaveBeenCalled())
      expect(textarea).toHaveValue('Retry this message')
    })

    it('should call onSend and reset the input when pressing Enter', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'Hello world')
      fireEvent.keyDown(textarea, {
        key: 'Enter',
        code: 'Enter',
        nativeEvent: { isComposing: false },
      })

      expect(onSend).toHaveBeenCalledWith('Hello world', [])
      expect(textarea).toHaveValue('')
    })

    it('should handle pasted text', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.click(textarea)
      await user.paste('Pasted text')

      expect(textarea).toHaveValue('Pasted text')
    })

    it('validates a file dropped on the input like a picked file', () => {
      render(<ChatInputArea visionConfig={mockVisionConfig} />)
      const file = new File(['x'], 'notes.exe', { type: 'application/x-msdownload' })

      fireEvent.drop(getTextarea()!, { dataTransfer: { types: ['Files'], files: [file] } })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'common.fileUploader.fileExtensionNotSupport application/x-msdownload',
      })
    })

    it('keeps the input interactive while ignoring file drops when upload is disabled', () => {
      render(<ChatInputArea visionConfig={{ enabled: false }} />)
      const textarea = getTextarea()!
      const files = [
        new File(['a'], 'a.png', { type: 'image/png' }),
        new File(['b'], 'b.png', { type: 'image/png' }),
      ]

      expect(textarea).toBeEnabled()
      fireEvent.dragEnter(textarea, { dataTransfer: { types: ['Files'], files } })
      expect(textarea.closest('[data-dragging]')).toBeNull()

      fireEvent.drop(textarea, { dataTransfer: { types: ['Files'], files } })
      expect(mockNotify).not.toHaveBeenCalled()
    })

    describe('Dropping files against the attachment limit', () => {
      const imageConfig: FileUpload = {
        ...mockVisionConfig,
        allowed_file_types: [SupportUploadFileTypes.image],
      }
      const image = (name: string) => new File([name], name, { type: 'image/png' })
      const dropFiles = (files: File[]) =>
        fireEvent.drop(getTextarea()!, { dataTransfer: { types: ['Files'], files } })

      beforeEach(() => {
        vi.mocked(uploadPublicFile).mockReturnValue(new Promise(() => {}))
      })

      it('rejects a multi-file drop with a count error when no limit is configured', () => {
        render(<ChatInputArea visionConfig={{ ...imageConfig, number_limits: undefined }} />)

        dropFiles([image('a.png'), image('b.png')])

        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'datasetCreation.stepOne.uploader.validation.count',
        })
        expect(uploadPublicFile).not.toHaveBeenCalled()
      })

      it('uploads only as many dropped files as the remaining attachment slots', async () => {
        initialFiles.value = [
          makeFile({ id: 'first', name: 'first.png' }),
          makeFile({ id: 'second', name: 'second.png' }),
        ]
        render(<ChatInputArea visionConfig={{ ...imageConfig, number_limits: 3 }} />)
        const dropped = [image('a.png'), image('b.png')]

        dropFiles(dropped)

        await waitFor(() => expect(uploadPublicFile).toHaveBeenCalled())
        expect(uploadPublicFile).toHaveBeenCalledTimes(1)
        expect(uploadPublicFile).toHaveBeenCalledWith(dropped[0], expect.any(Function))
      })

      it('ignores drops while the attachments are full and accepts one once a slot frees', async () => {
        const user = userEvent.setup()
        initialFiles.value = [makeFile({ id: 'only', name: 'only.png' })]
        render(<ChatInputArea visionConfig={{ ...imageConfig, number_limits: 1 }} />)
        const textarea = getTextarea()!
        const ignored = image('ignored.png')
        const accepted = image('accepted.png')

        fireEvent.dragEnter(textarea, { dataTransfer: { types: ['Files'], files: [ignored] } })
        expect(textarea.closest('[data-dragging]')).toBeNull()
        dropFiles([ignored])

        await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
        dropFiles([accepted])

        await waitFor(() =>
          expect(uploadPublicFile).toHaveBeenCalledWith(accepted, expect.any(Function)),
        )
        expect(uploadPublicFile).toHaveBeenCalledTimes(1)
        expect(mockNotify).not.toHaveBeenCalled()
      })
    })
  })

  // -------------------------------------------------------------------------
  describe('History Navigation', () => {
    it('should navigate back in history with Meta+ArrowUp', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea onSend={vi.fn()} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'First{Enter}')
      await user.type(textarea, 'Second{Enter}')

      await user.type(textarea, '{Meta>}{ArrowUp}{/Meta}')
      expect(textarea).toHaveValue('Second')

      await user.type(textarea, '{Meta>}{ArrowUp}{/Meta}')
      expect(textarea).toHaveValue('First')
    })

    it('should navigate forward in history with Meta+ArrowDown', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea onSend={vi.fn()} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'First{Enter}')
      await user.type(textarea, 'Second{Enter}')

      await user.type(textarea, '{Meta>}{ArrowUp}{/Meta}') // Second
      await user.type(textarea, '{Meta>}{ArrowUp}{/Meta}') // First
      await user.type(textarea, '{Meta>}{ArrowDown}{/Meta}') // Second

      expect(textarea).toHaveValue('Second')
    })

    it('should NOT navigate history when typing regular text and pressing ArrowUp', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea onSend={vi.fn()} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'First{Enter}')
      await user.type(textarea, 'Some text')
      await user.keyboard('{ArrowUp}')

      expect(textarea).toHaveValue('Some text')
    })

    it('should handle ArrowUp when history is empty', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.keyboard('{Meta>}{ArrowUp}{/Meta}')
      expect(textarea).toHaveValue('')
    })

    it('should handle ArrowDown at history boundary', async () => {
      const user = userEvent.setup({ delay: null })
      render(<ChatInputArea onSend={vi.fn()} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'First{Enter}')
      await user.type(textarea, '{Meta>}{ArrowUp}{/Meta}') // First
      await user.type(textarea, '{Meta>}{ArrowDown}{/Meta}') // empty
      await user.type(textarea, '{Meta>}{ArrowDown}{/Meta}') // still empty

      expect(textarea).toHaveValue('')
    })
  })

  // -------------------------------------------------------------------------
  describe('Voice Input', () => {
    it('should hide the voice input button without an API target', () => {
      render(
        <ChatInputArea speechToTextConfig={{ enabled: true }} visionConfig={mockVisionConfig} />,
      )
      expect(
        screen.queryByRole('button', { name: 'common.voiceInput.start' }),
      ).not.toBeInTheDocument()
    })

    it('should keep the active recorder when the chat input rerenders', async () => {
      const user = userEvent.setup({ delay: null })
      const { rerender } = render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await screen.findByRole('button', { name: 'common.voiceInput.stop' })

      rerender(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )

      expect(startVoiceRecorder).toHaveBeenCalledTimes(1)
      expect(recorderCancel).not.toHaveBeenCalled()
    })

    it('should toast the translated reason when transcription fails with an HTTP error', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(transcribeAudio).mockRejectedValueOnce(
        createHttpError(new Response(null, { status: 415 }), {
          code: 'unsupported_audio_type',
          message: 'Audio type not allowed.',
        }),
      )
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() =>
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'requestErrors.code.unsupported_audio_type',
        }),
      )
    })

    it('should toast the network reason when transcription fails without a response', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(transcribeAudio).mockRejectedValueOnce(new TypeError('Failed to fetch'))
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() =>
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'requestErrors.generic.network',
        }),
      )
    })

    it('should focus the textarea at the end of converted voice text', async () => {
      const user = userEvent.setup({ delay: null })
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const textarea = getTextarea()!

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() => expect(textarea).toHaveValue('Converted voice text'))
      await waitFor(() => expect(textarea).toHaveFocus())
      expect(textarea.selectionStart).toBe(textarea.value.length)
      expect(textarea.selectionEnd).toBe(textarea.value.length)
    })

    it('should focus the textarea when conversion completes while focus is in the voice input', async () => {
      const user = userEvent.setup({ delay: null })
      let resolveTranscription!: (value: { text: string }) => void
      vi.mocked(transcribeAudio).mockReturnValueOnce(
        new Promise((resolve) => {
          resolveTranscription = resolve
        }),
      )
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const textarea = getTextarea()!

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))
      const cancelButton = await screen.findByRole('button', { name: 'common.operation.cancel' })
      cancelButton.focus()
      await act(async () => resolveTranscription({ text: 'Converted voice text' }))

      await waitFor(() => expect(textarea).toHaveFocus())
      expect(textarea).toHaveValue('Converted voice text')
    })

    it('should preserve focus when the user moves elsewhere during transcription', async () => {
      const user = userEvent.setup({ delay: null })
      let resolveTranscription!: (value: { text: string }) => void
      vi.mocked(transcribeAudio).mockReturnValueOnce(
        new Promise((resolve) => {
          resolveTranscription = resolve
        }),
      )
      render(
        <>
          <button type="button">Elsewhere</button>
          <ChatInputArea
            speechToTextConfig={{ enabled: true }}
            speechToTextTarget={speechToTextTarget}
            visionConfig={mockVisionConfig}
          />
        </>,
      )
      const textarea = getTextarea()!
      const elsewhereButton = screen.getByRole('button', { name: 'Elsewhere' })

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))
      await waitFor(() => expect(transcribeAudio).toHaveBeenCalledTimes(1))
      await user.click(elsewhereButton)
      await act(async () => resolveTranscription({ text: 'Converted voice text' }))

      await waitFor(() => expect(textarea).toHaveValue('Converted voice text'))
      expect(elsewhereButton).toHaveFocus()
    })

    it('should wait for the owning draft before transcription', async () => {
      const user = userEvent.setup({ delay: null })
      let finishSave!: () => void
      const onBeforeSpeechToText = vi.fn(
        () =>
          new Promise<void>((resolve) => {
            finishSave = resolve
          }),
      )
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          onBeforeSpeechToText={onBeforeSpeechToText}
          visionConfig={mockVisionConfig}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() => expect(onBeforeSpeechToText).toHaveBeenCalledTimes(1))
      expect(transcribeAudio).not.toHaveBeenCalled()
      await act(async () => finishSave())
      await waitFor(() => expect(transcribeAudio).toHaveBeenCalledTimes(1))
      expect(getTextarea()).toHaveValue('Converted voice text')
    })

    it('should restore focus to the voice input trigger when conversion is cancelled', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(transcribeAudio).mockImplementationOnce(() => new Promise(() => {}))
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const voiceInputButton = screen.getByRole('button', { name: 'common.voiceInput.start' })

      await user.click(voiceInputButton)
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      const cancelBtn = await screen.findByRole('button', { name: 'common.operation.cancel' })
      await user.click(cancelBtn)

      await waitFor(() => {
        expect(screen.queryByText(/voiceInput.converting/i)).not.toBeInTheDocument()
      })
      await waitFor(() => expect(voiceInputButton).toHaveFocus())
    })

    it('should restore focus to the voice input trigger when setup is cancelled', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(startVoiceRecorder).mockReturnValueOnce(new Promise(() => {}))
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const voiceInputButton = screen.getByRole('button', { name: 'common.voiceInput.start' })

      await user.click(voiceInputButton)
      await user.click(await screen.findByRole('button', { name: 'common.operation.cancel' }))

      await waitFor(() => expect(voiceInputButton).toHaveFocus())
    })

    it('should restore focus to the voice input trigger when stopping the recorder fails', async () => {
      const user = userEvent.setup({ delay: null })
      recorderStop.mockRejectedValueOnce(new Error('Recorder failed'))
      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const voiceInputButton = screen.getByRole('button', { name: 'common.voiceInput.start' })

      await user.click(voiceInputButton)
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() => {
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'common.api.actionFailed',
        })
      })
      await waitFor(() => expect(voiceInputButton).toHaveFocus())
    })

    it('should preserve focus when the user moves elsewhere before transcription fails', async () => {
      const user = userEvent.setup({ delay: null })
      let rejectTranscription!: (reason?: unknown) => void
      vi.mocked(transcribeAudio).mockReturnValueOnce(
        new Promise((_resolve, reject) => {
          rejectTranscription = reject
        }),
      )
      render(
        <>
          <button type="button">Elsewhere</button>
          <ChatInputArea
            speechToTextConfig={{ enabled: true }}
            speechToTextTarget={speechToTextTarget}
            visionConfig={mockVisionConfig}
          />
        </>,
      )
      const elsewhereButton = screen.getByRole('button', { name: 'Elsewhere' })

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))
      await waitFor(() => expect(transcribeAudio).toHaveBeenCalledTimes(1))
      await user.click(elsewhereButton)
      await act(async () => rejectTranscription(new Error('API error')))

      await waitFor(() => {
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'common.api.actionFailed',
        })
      })
      expect(elsewhereButton).toHaveFocus()
    })

    it('should show error toast when voice permission is denied', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(startVoiceRecorder).mockRejectedValueOnce(
        new DOMException('Permission denied', 'NotAllowedError'),
      )

      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))

      await waitFor(() => {
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'common.voiceInput.notAllow',
        })
      })
    })

    it('should show a generic error when voice input setup fails after permission', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(startVoiceRecorder).mockRejectedValueOnce(new Error('AudioWorklet unavailable'))

      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )
      const voiceInputButton = screen.getByRole('button', { name: 'common.voiceInput.start' })

      await user.click(voiceInputButton)

      await waitFor(() => {
        expect(mockNotify).toHaveBeenCalledWith({
          type: 'error',
          message: 'common.api.actionFailed',
        })
      })
      expect(voiceInputButton).toHaveFocus()
    })

    it('should handle empty converted text in VoiceInput', async () => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(transcribeAudio).mockResolvedValueOnce({ text: '' })

      render(
        <ChatInputArea
          speechToTextConfig={{ enabled: true }}
          speechToTextTarget={speechToTextTarget}
          visionConfig={mockVisionConfig}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'common.voiceInput.start' }))
      await user.click(await screen.findByRole('button', { name: 'common.voiceInput.stop' }))

      await waitFor(() => {
        expect(screen.queryByText(/voiceInput.converting/i)).not.toBeInTheDocument()
      })
      expect(getTextarea()!).toHaveValue('')
    })
  })

  // -------------------------------------------------------------------------
  describe('Validation & Constraints', () => {
    it('should disable send when query is blank', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)

      const sendButton = screen.getByRole('button', { name: 'common.operation.send' })
      expect(sendButton).toBeDisabled()

      await user.click(sendButton)
      expect(onSend).not.toHaveBeenCalled()
      expect(mockNotify).not.toHaveBeenCalled()

      await user.type(getTextarea()!, '   ')
      expect(sendButton).toBeDisabled()
    })

    it('should notify and NOT send while bot is responding', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} isResponding visionConfig={mockVisionConfig} />)

      await user.type(getTextarea()!, 'Hello')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))
      expect(onSend).not.toHaveBeenCalled()
      expect(mockNotify).toHaveBeenCalledWith(expect.objectContaining({ type: 'info' }))
    })

    it('should NOT send while file upload is in progress', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      initialFiles.value = [makeFile({ uploadedId: '', progress: 50 })]

      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      await user.type(getTextarea()!, 'Hello')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      expect(onSend).not.toHaveBeenCalled()
      expect(mockNotify).toHaveBeenCalledWith(expect.objectContaining({ type: 'info' }))
    })

    it('should send successfully with completed file uploads', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      const completedFile = makeFile()
      initialFiles.value = [completedFile]

      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      await user.type(getTextarea()!, 'Hello')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      expect(onSend).toHaveBeenCalledWith('Hello', [completedFile])
      expect(screen.queryByText(completedFile.name)).not.toBeInTheDocument()
    })

    it('sends a remote attachment without requiring a local upload ID', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      const remoteFile = makeFile({
        id: 'remote',
        transferMethod: TransferMethod.remote_url,
        uploadedId: '',
      })
      initialFiles.value = [remoteFile]

      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      await user.type(getTextarea()!, 'Remote test')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      expect(onSend).toHaveBeenCalledWith('Remote test', [remoteFile])
    })

    it('preserves the query and reports a missing required input', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(
        <ChatInputArea
          onSend={onSend}
          visionConfig={mockVisionConfig}
          inputsForm={[
            {
              type: InputVarType.textInput,
              variable: 'name',
              label: 'Name',
              required: true,
              hide: false,
            },
          ]}
        />,
      )

      await user.type(getTextarea()!, 'Validation fail')
      await user.click(screen.getByRole('button', { name: 'common.operation.send' }))

      expect(onSend).not.toHaveBeenCalled()
      expect(getTextarea()).toHaveValue('Validation fail')
      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'appDebug.errorMessage.valueOfVarRequired:{"key":"Name"}',
      })
    })
  })

  // -------------------------------------------------------------------------
  describe('Special Keyboard & Composition Events', () => {
    it('should NOT send on Enter if Shift is pressed', async () => {
      const user = userEvent.setup({ delay: null })
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      await user.type(textarea, 'Hello')
      await user.keyboard('{Shift>}{Enter}{/Shift}')
      expect(onSend).not.toHaveBeenCalled()
      expect(getTextarea()).toHaveValue('Hello\n')
    })

    it('should block Enter key during composition', async () => {
      vi.useFakeTimers()
      const onSend = vi.fn()
      render(<ChatInputArea onSend={onSend} visionConfig={mockVisionConfig} />)
      const textarea = getTextarea()!

      fireEvent.compositionStart(textarea)
      fireEvent.change(textarea, { target: { value: 'Composing' } })
      fireEvent.keyDown(textarea, {
        key: 'Enter',
        code: 'Enter',
        nativeEvent: { isComposing: true },
      })

      expect(onSend).not.toHaveBeenCalled()

      fireEvent.compositionEnd(textarea)
      fireEvent.compositionStart(textarea)
      act(() => vi.advanceTimersByTime(60))
      fireEvent.keyDown(textarea, { key: 'Enter', code: 'Enter' })
      expect(onSend).not.toHaveBeenCalled()
      fireEvent.compositionEnd(textarea)
      act(() => vi.advanceTimersByTime(60))

      fireEvent.keyDown(textarea, {
        key: 'Enter',
        code: 'Enter',
        nativeEvent: { isComposing: false },
      })

      expect(onSend).toHaveBeenCalledExactlyOnceWith('Composing', [])
      vi.useRealTimers()
    })
  })

  // -------------------------------------------------------------------------

  // -------------------------------------------------------------------------
  describe('Feature Bar', () => {
    it('should render footer notice with an accessible infotip', async () => {
      const user = userEvent.setup({ delay: null })
      const footerNotice = 'Agent runs in a Linux sandbox.'
      const footerNoticeTooltip =
        'For Dify Community Edition, each of your agents runs in a Linux 7.0.0-10060-aws sandbox environment within your docker. Your edits to the environment via Build Chats are persistent.'
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          footerNotice={footerNotice}
          footerNoticeTooltip={footerNoticeTooltip}
        />,
      )

      expect(screen.getByText(footerNotice)).toBeInTheDocument()
      expect(screen.queryByText(footerNoticeTooltip)).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: footerNotice }))

      const dialog = await screen.findByRole('dialog', { name: footerNotice })
      expect(dialog).toHaveTextContent(footerNoticeTooltip)
    })

    it('should call onFeatureBarClick when clicked', async () => {
      const user = userEvent.setup({ delay: null })
      const onFeatureBarClick = vi.fn()
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          showFeatureBar
          onFeatureBarClick={onFeatureBarClick}
        />,
      )

      await user.click(screen.getByText(/feature.bar.empty/i))
      expect(onFeatureBarClick).toHaveBeenCalledWith(true)
    })

    it('should NOT call onFeatureBarClick when readonly', async () => {
      const user = userEvent.setup({ delay: null })
      const onFeatureBarClick = vi.fn()
      render(
        <ChatInputArea
          visionConfig={mockVisionConfig}
          showFeatureBar
          onFeatureBarClick={onFeatureBarClick}
          readonly
        />,
      )

      await user.click(screen.getByText(/feature.bar.empty/i))
      expect(onFeatureBarClick).not.toHaveBeenCalled()
    })
  })
})
