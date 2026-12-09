import { toast } from '@langgenius/dify-ui/toast'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { AgentBuildChat } from '../build-chat'
import { AgentPreviewChat } from '../preview-chat'

const upload = vi.hoisted(() => vi.fn<typeof import('@/service/base').upload>())

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  upload,
}))

vi.mock('@/next/navigation', () => ({
  useParams: () => ({ agentId: 'agent-1' }),
  usePathname: () => '/agents/agent-1/configure',
}))

vi.mock('@langgenius/dify-ui/toast', () => ({ toast: { error: vi.fn() } }))

vi.mock('../chat-conversation', () => ({ AgentPreviewChatConversation: () => null }))

beforeEach(() => {
  vi.clearAllMocks()
})

it.each([
  ['Build', AgentBuildChat],
  ['Preview', AgentPreviewChat],
] as const)('applies the system attachment limits in %s', async (_mode, Chat) => {
  const { queryClient, wrapper } = createConsoleQueryWrapper()
  const agent = createAgentFixture()
  queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: agent.id } } }),
    agent,
  )
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(createFileUploadConfigFixture({ file_size_limit: 50, image_file_size_limit: 1 })),
  )
  upload.mockResolvedValue({ id: 'uploaded-1' })
  render(
    <Chat
      agentId={agent.id}
      agentSoulConfig={{
        app_features: {
          file_upload: {
            enabled: true,
            allowed_file_types: ['document', 'image'],
            number_limits: 2,
          },
        },
      }}
      clearChatList={false}
      onClearChatListChange={vi.fn()}
    />,
    { wrapper },
  )

  const attachment = { name: 'common.fileUploader.uploadFromComputer' }
  const input = screen.getByRole('textbox')
  expect(screen.queryByRole('button', attachment)).not.toBeInTheDocument()
  fireEvent.change(input, { target: { value: 'Read this report' } })
  await screen.findByRole('button', attachment)
  expect(input).toHaveValue('Read this report')

  const mib = 1024 * 1024
  const pdf = new File([new ArrayBuffer(Math.round(28.62 * mib))], 'report.pdf', {
    type: 'application/pdf',
  })
  const image = new File([new ArrayBuffer(2 * mib)], 'photo.png', { type: 'image/png' })
  fireEvent.drop(input, { dataTransfer: { files: [pdf] } })
  fireEvent.drop(input, { dataTransfer: { files: [image] } })

  await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
  expect(upload.mock.calls[0]?.[0].data.get('file')).toHaveProperty('name', pdf.name)
  expect(toast.error).toHaveBeenCalledExactlyOnceWith(expect.stringContaining('1.00 MB'))
})
