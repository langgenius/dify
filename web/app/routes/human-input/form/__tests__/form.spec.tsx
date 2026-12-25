import type { LegacyHumanInputFormData } from '@/features/human-input/form/types'
import { ORPCError } from '@orpc/client'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { UserActionButtonType } from '@/app/components/workflow/nodes/human-input/types'
import { InputVarType, SupportUploadFileTypes } from '@/app/components/workflow/types'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { TransferMethod } from '@/types/app'
import FormContent from '../form'

const navigation = createTestNavigation({ url: '/chat/token-123', params: { token: 'token-123' } })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const releaseGate = vi.hoisted(() => ({ enabled: true }))
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return releaseGate.enabled
  },
}))

const { mockGetForm, mockSubmitForm, mockUploadLocal, mockUploadRemote } = vi.hoisted(() => ({
  mockGetForm: vi.fn(),
  mockSubmitForm: vi.fn(),
  mockUploadLocal: vi.fn<typeof import('@/service/share').uploadHumanInputFormLocalFile>(),
  mockUploadRemote: vi.fn(),
}))

vi.mock('@/service/webapp', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/webapp')>()
  const { createWebAppQuery } = await import('@/service/webapp/webapp-query')
  const webAppClient = {
    ...actual.webAppClient,
    form: {
      ...actual.webAppClient.form,
      humanInput: {
        ...actual.webAppClient.form.humanInput,
        byFormToken: {
          ...actual.webAppClient.form.humanInput.byFormToken,
          get: mockGetForm,
        },
      },
    },
  }
  return {
    ...actual,
    webAppClient,
    webAppQuery: createWebAppQuery(webAppClient),
  }
})
vi.mock('@/service/share', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/share')>()),
  submitHumanInputForm: mockSubmitForm,
  uploadHumanInputFormLocalFile: mockUploadLocal,
  uploadHumanInputFormRemoteFileInfo: mockUploadRemote,
}))

const uploadLocalAttachment = async (user: ReturnType<typeof userEvent.setup>) => {
  // The native file input currently has no accessible label.
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  await user.upload(input, new File(['review'], 'review.pdf', { type: 'application/pdf' }))
  await waitFor(() => expect(mockUploadLocal).toHaveBeenCalledOnce())
  return mockUploadLocal.mock.calls[0]![0]
}

const completeUpload = async () => {
  await act(async () => {
    mockUploadLocal.mock.calls[0]![0].onSuccessCallback({
      id: 'upload-file-1',
      name: 'review.pdf',
      size: 6,
      mime_type: 'application/pdf',
      extension: 'pdf',
      created_by: 'form-user',
      created_at: 0,
      preview_url: null,
      source_url: '',
    })
  })
}

const originalTitle = document.title

const formData: LegacyHumanInputFormData = {
  site: {
    site: {
      title: 'Review App',
      icon_type: 'emoji',
      icon: 'R',
      icon_background: '#fff',
      icon_url: '',
      default_language: 'en-US',
      description: '',
      copyright: '',
      privacy_policy: '',
      custom_disclaimer: '',
      prompt_public: false,
      use_icon_as_answer_icon: false,
    },
  },
  form_content: '{{#$output.summary#}} {{#$output.attachments#}}',
  inputs: [
    {
      type: InputVarType.paragraph,
      output_variable_name: 'summary',
      default: {
        type: 'constant',
        value: 'initial summary',
        selector: [],
      },
    },
    {
      type: InputVarType.multiFiles,
      output_variable_name: 'attachments',
      allowed_file_extensions: ['.pdf'],
      allowed_file_types: [SupportUploadFileTypes.document],
      allowed_file_upload_methods: [TransferMethod.local_file, TransferMethod.remote_url],
      number_limits: 3,
    },
  ],
  resolved_default_values: {},
  user_actions: [
    {
      id: 'approve',
      title: 'Approve',
      button_style: UserActionButtonType.Primary,
    },
  ],
  expiration_time: Math.floor(Date.now() / 1000) + 3600,
}

const resetFormMocks = (enabled: boolean) => {
  releaseGate.enabled = enabled
  mockGetForm.mockReset()
  mockSubmitForm.mockReset()
  mockGetForm.mockResolvedValue(formData)
  mockSubmitForm.mockResolvedValue({})
  mockUploadLocal.mockReset().mockResolvedValue(undefined)
  mockUploadRemote.mockReset().mockResolvedValue({
    id: 'remote-file',
    name: 'review.pdf',
    mime_type: 'application/pdf',
    size: 6,
    url: 'https://example.com/review.pdf',
  })
}

async function expectSubmissionBlockedUntilReady(hooks?: {
  onMissingAttachments?: () => void
  onMissingSummary?: (summary: HTMLElement) => void
}) {
  const user = userEvent.setup()
  render(<FormContent />)
  const approve = await screen.findByRole('button', { name: 'Approve' })
  await user.click(approve)
  expect(mockSubmitForm).not.toHaveBeenCalled()
  hooks?.onMissingAttachments?.()

  const upload = await uploadLocalAttachment(user)
  act(() => upload.onProgressCallback(50))
  await user.click(approve)
  expect(mockSubmitForm).not.toHaveBeenCalled()
  await completeUpload()
  expect(approve).toBeEnabled()
  const summary = screen.getByRole('textbox', { name: 'summary' })
  await user.clear(summary)
  await user.click(approve)
  expect(mockSubmitForm).not.toHaveBeenCalled()
  hooks?.onMissingSummary?.(summary)

  await user.type(summary, 'ready')
  await user.click(approve)
  await waitFor(() =>
    expect(mockSubmitForm).toHaveBeenCalledExactlyOnceWith(
      'token-123',
      expect.objectContaining({
        action: 'approve',
        inputs: expect.objectContaining({ summary: 'ready' }),
      }),
    ),
  )
}

describe.each([false, true])('Human input share form with IM gate %s', (enabled) => {
  beforeEach(() => {
    resetFormMocks(enabled)
  })

  afterEach(() => {
    document.title = originalTitle
  })

  it('moves from loading to the requested form and updates its document title', async () => {
    let resolve!: (data: LegacyHumanInputFormData) => void
    mockGetForm.mockReturnValue(
      new Promise<LegacyHumanInputFormData>((done) => {
        resolve = done
      }),
    )
    render(<FormContent />)

    expect(screen.getByLabelText('common.loading')).toBeInTheDocument()
    expect(document.title).toBe('common.loading - Dify')
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()

    await act(async () => resolve(formData))

    expect(await screen.findByRole('textbox', { name: 'summary' })).toHaveValue('initial summary')
    expect(mockGetForm).toHaveBeenCalledExactlyOnceWith(
      { params: { form_token: 'token-123' } },
      expect.anything(),
    )
    expect(document.title).toBe('Review App - Dify')
    expect(screen.queryByLabelText('common.loading')).not.toBeInTheDocument()
  })

  it('keeps both attachment upload methods scoped to the legacy form token', async () => {
    const user = userEvent.setup()
    render(<FormContent />)

    await screen.findByRole('textbox', { name: 'summary' })
    await uploadLocalAttachment(user)
    await completeUpload()
    await user.click(screen.getByRole('button', { name: 'common.fileUploader.pasteFileLink' }))
    await user.type(
      screen.getByPlaceholderText('common.fileUploader.pasteFileLinkInputPlaceholder'),
      'https://example.com/review.pdf',
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.ok' }))
    await screen.findByText('https://example.com/review.pdf')

    expect(mockUploadLocal).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        formToken: 'token-123',
        file: expect.any(File),
      }),
    )
    expect(mockUploadRemote).toHaveBeenCalledExactlyOnceWith(
      'token-123',
      'https://example.com/review.pdf',
    )
  })

  async function expectTerminalStatus(code: string, title: string, expectedDocumentTitle: string) {
    mockGetForm.mockRejectedValue(new ORPCError(code))
    render(<FormContent />)

    expect(await screen.findByText(title)).toBeInTheDocument()
    expect(document.title).toBe(`${expectedDocumentTitle} - Dify`)
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.getByText('share.chat.poweredBy')).toBeInTheDocument()
  }

  it.each([
    {
      code: 'human_input_form_expired',
      title: 'share.humanInput.sorry',
      subtitle: 'share.humanInput.expired',
    },
    {
      code: 'human_input_form_submitted',
      title: 'share.humanInput.sorry',
      subtitle: 'share.humanInput.completed',
    },
  ])(
    'shows the terminal status and submission ID for $code without exposing an editable form',
    async ({ code, title, subtitle }) => {
      await expectTerminalStatus(code, title, subtitle)
      expect(screen.getByText(subtitle)).toBeInTheDocument()
      expect(
        screen.getByText('share.humanInput.submissionID:{"id":"token-123"}'),
      ).toBeInTheDocument()
    },
  )

  it.each([
    {
      code: 'web_form_rate_limit_exceeded',
      title: 'share.humanInput.rateLimitExceeded',
    },
    {
      code: 'not_found',
      title: 'share.humanInput.formNotFound',
    },
  ])(
    'shows the terminal status for $code without exposing an editable form or submission ID',
    async ({ code, title }) => {
      await expectTerminalStatus(code, title, title)
      expect(screen.queryByText(/share.humanInput.submissionID/)).not.toBeInTheDocument()
    },
  )

  it('preserves edited text when an earlier upload callback completes and submits serialized values', async () => {
    const user = userEvent.setup()
    render(<FormContent />)
    const summary = await screen.findByRole('textbox', { name: 'summary' })
    await uploadLocalAttachment(user)
    await user.clear(summary)
    await user.type(summary, 'updated summary')
    await completeUpload()
    expect(summary).toHaveValue('updated summary')
    await user.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(mockSubmitForm).toHaveBeenCalledExactlyOnceWith('token-123', {
        action: 'approve',
        inputs: {
          summary: 'updated summary',
          attachments: [
            {
              type: 'document',
              transfer_method: TransferMethod.local_file,
              url: '',
              upload_file_id: 'upload-file-1',
            },
          ],
        },
      }),
    )
    expect(await screen.findByText('share.humanInput.thanks')).toBeInTheDocument()
    expect(screen.getByText('share.humanInput.recorded')).toBeInTheDocument()
    expect(screen.getByText('share.humanInput.submissionID:{"id":"token-123"}')).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'summary' })).not.toBeInTheDocument()
    expect(document.title).toBe('share.humanInput.thanks - Dify')
  })

  it('preserves initialized defaults when upload completes without a text edit', async () => {
    const user = userEvent.setup()
    render(<FormContent />)
    await screen.findByRole('textbox', { name: 'summary' })
    await uploadLocalAttachment(user)
    await completeUpload()
    await user.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(mockSubmitForm).toHaveBeenCalledWith(
        'token-123',
        expect.objectContaining({
          inputs: expect.objectContaining({ summary: 'initial summary' }),
        }),
      ),
    )
  })

  it('hides branding when removal is enabled', async () => {
    mockGetForm.mockResolvedValue({
      ...formData,
      site: { ...formData.site, custom_config: { remove_webapp_brand: true } },
    })
    render(<FormContent />)
    await screen.findByRole('textbox', { name: 'summary' })
    expect(screen.queryByText('share.chat.poweredBy')).not.toBeInTheDocument()
    expect(screen.queryByRole('img', { name: 'Dify' })).not.toBeInTheDocument()
  })

  it('renders the configured custom branding logo', async () => {
    mockGetForm.mockResolvedValue({
      ...formData,
      site: {
        ...formData.site,
        custom_config: {
          remove_webapp_brand: false,
          replace_webapp_logo: 'https://example.com/custom-logo.png',
        },
      },
    })
    render(<FormContent />)
    expect(await screen.findByRole('img', { name: 'logo' })).toHaveAttribute(
      'src',
      'https://example.com/custom-logo.png',
    )
    expect(screen.getByText('share.chat.poweredBy')).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: 'Dify' })).not.toBeInTheDocument()
  })
})

describe('Human input share form validation by IM gate', () => {
  afterEach(() => {
    document.title = originalTitle
  })

  it('blocks submission until required text and uploaded files are ready when IM gate is disabled', async () => {
    resetFormMocks(false)
    await expectSubmissionBlockedUntilReady()
  })

  it('blocks submission and displays field errors until required text and uploaded files are ready when IM gate is enabled', async () => {
    resetFormMocks(true)
    await expectSubmissionBlockedUntilReady({
      onMissingAttachments: () => {
        expect(
          screen.getByText('common.errorMsg.fieldRequired:{"field":"attachments"}'),
        ).toBeInTheDocument()
      },
      onMissingSummary: (summary) => {
        expect(summary).toHaveAccessibleDescription(
          'common.errorMsg.fieldRequired:{"field":"summary"}',
        )
      },
    })
  })
})
