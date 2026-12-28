import type { ExternalTestFileResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { page } from 'vite-plus/test/browser'
import { toast } from '@/app/notifications'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { act } from '@/test/react-act'
import { renderTestPanel, testResult, waitForTestPageLeave } from './test-run-fixture'

// boundary: real translations and real form/attachment controls remain mounted.
vi.mock('react-i18next', async (importOriginal) => importOriginal())
const fake = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        testFiles: {
          post: () => lease(),
          pasteLink: { post: () => lease() },
          byLeaseId: { delete: () => undefined },
        },
        tests: { post: () => testResult('succeeded') },
      },
    },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' as const }) } },
  },
})
const api = {
  get capabilities() {
    return fake.console.externalAgents.capabilities.get
  },
  get upload() {
    return fake.console.externalAgents.byAgentId.testFiles.post
  },
  get paste() {
    return fake.console.externalAgents.byAgentId.testFiles.pasteLink.post
  },
  get release() {
    return fake.console.externalAgents.byAgentId.testFiles.byLeaseId.delete
  },
  get start() {
    return fake.console.externalAgents.byAgentId.tests.post
  },
  get leave() {
    return fake.console.externalAgentTests.leavePage.post
  },
}
const panel = () => page.getByRole('dialog', { name: 'Test agent', exact: true })
const pasteDialog = () => page.getByRole('dialog', { name: 'Paste file link', exact: true })
function lease(overrides: Partial<ExternalTestFileResponse> = {}): ExternalTestFileResponse {
  return {
    lease_id: '77777777-7777-4777-8777-777777777777',
    file_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
    filename: 'inferred.pdf',
    media_type: 'application/pdf',
    size: 100,
    expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    url: 'https://files.example.test/input',
    url_expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    ...overrides,
  }
}
async function pasteLink() {
  await panel().getByRole('button', { name: 'Paste file link', exact: true }).click()
  await pasteDialog()
    .getByRole('textbox', { name: 'File link', exact: true })
    .fill('https://files.example.test/download?id=1')
  await pasteDialog().getByRole('button', { name: 'Add', exact: true }).click()
  await expect.element(pasteDialog()).not.toBeInTheDocument()
}
waitForTestPageLeave(() => api.leave)

beforeEach(({ onTestFinished }) => {
  onTestFinished(() => toast.dismiss())
})

it('shows a file count rejection inside the open link form', async () => {
  const capabilities = createExternalAgentCapabilities()
  api.capabilities.mockResolvedValue({
    ...capabilities,
    limits: {
      ...capabilities.limits,
      files: {
        max_files: 1,
        max_document_bytes: 1_000,
        max_image_bytes: 1_000,
        max_total_bytes: 1_000,
      },
    },
  })
  await renderTestPanel()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await pasteLink()
  await expect.element(panel().getByText('inferred.pdf', { exact: true })).toBeVisible()
  await panel().getByRole('button', { name: 'Paste file link', exact: true }).click()
  const link = pasteDialog().getByRole('textbox', { name: 'File link', exact: true })
  await link.fill('https://files.example.test/extra.pdf')
  await pasteDialog().getByRole('button', { name: 'Add', exact: true }).click()
  await expect
    .element(pasteDialog().getByRole('alert'))
    .toHaveTextContent('Choose at most 1 files.')
  await expect.element(link).toHaveValue('https://files.example.test/extra.pdf')
  expect(api.paste).toHaveBeenCalledTimes(1)
})

it.each([
  {
    name: 'unsupported inferred MIME',
    mediaType: 'image/png',
    size: 2,
    documentLimit: 1000,
    error: 'This agent does not support this file type.',
  },
  {
    name: 'oversized inferred content',
    mediaType: 'application/pdf',
    size: 100,
    documentLimit: 4,
    error: 'The file exceeds the 4.00 bytes limit.',
  },
])(
  'validates $name and retains the URL for a real retry',
  async ({ mediaType, size, documentLimit, error }) => {
    const capabilities = createExternalAgentCapabilities()
    api.capabilities.mockResolvedValue({
      ...capabilities,
      limits: {
        ...capabilities.limits,
        files: {
          max_files: 5,
          max_document_bytes: documentLimit,
          max_image_bytes: 1000,
          max_total_bytes: 1000,
        },
      },
    })
    api.paste
      .mockResolvedValueOnce(lease({ media_type: mediaType, size }))
      .mockResolvedValue(lease({ size: 2, media_type: 'Application/X-PDF; charset=binary' }))
    await renderTestPanel()
    await page.getByRole('button', { name: 'Test agent', exact: true }).click()
    await panel().getByRole('textbox', { name: 'Task', exact: true }).fill('Read this file.')
    await pasteLink()
    await expect.element(panel().getByText(error, { exact: true })).toBeVisible()
    await expect
      .element(panel().getByRole('button', { name: 'Retry download', exact: true }))
      .toBeVisible()
    await expect
      .element(panel().getByRole('button', { name: 'Run test', exact: true }))
      .toHaveAttribute('aria-disabled', 'true')
    expect(api.release).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: testResult().metadata.agent_id, lease_id: lease().lease_id },
    })
    expect(api.start).not.toHaveBeenCalled()
    await panel().getByRole('button', { name: 'Retry download', exact: true }).click()
    await expect.element(panel().getByText('inferred.pdf', { exact: true })).toBeVisible()
    await expect
      .element(panel().getByRole('button', { name: 'Run test', exact: true }))
      .toBeEnabled()
    expect(api.paste).toHaveBeenCalledTimes(2)
    expect(api.paste.mock.calls[1]![0]).toEqual(api.paste.mock.calls[0]![0])
    expect(api.paste.mock.calls[0]![0].body).toEqual({
      url: 'https://files.example.test/download?id=1',
      page_session_id: expect.any(String),
    })
    await panel().getByRole('button', { name: 'Run test', exact: true }).click()
    await expect
      .poll(() => api.start.mock.calls[0]?.[0].body.input_lease_ids)
      .toEqual([lease().lease_id])
  },
)

it('validates a late pasted response against the current concurrent local upload total', async () => {
  const pasted = createDeferred<ExternalTestFileResponse>()
  const uploaded = createDeferred<ExternalTestFileResponse>()
  const capabilities = createExternalAgentCapabilities()
  api.capabilities.mockResolvedValue({
    ...capabilities,
    limits: {
      ...capabilities.limits,
      files: {
        max_files: 5,
        max_document_bytes: 1000,
        max_image_bytes: 1000,
        max_total_bytes: 150,
      },
    },
  })
  api.paste.mockReturnValue(pasted.promise)
  api.upload.mockReturnValue(uploaded.promise)
  await renderTestPanel()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await panel().getByRole('textbox', { name: 'Task', exact: true }).fill('Read both files.')
  await pasteLink()
  await panel()
    .getByTestId('external-agent-local-file-input')
    .upload(new File(['x'.repeat(100)], 'notes.txt', { type: 'text/plain' }))
  await expect.poll(() => api.upload.mock.calls.length).toBe(1)
  await act(async () => pasted.resolve(lease()))
  await expect
    .element(
      panel().getByText('The selected files exceed the 150.00 bytes total limit.', { exact: true }),
    )
    .toBeVisible()
  await act(async () =>
    uploaded.resolve(
      lease({
        lease_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        filename: 'notes.txt',
        media_type: 'text/plain',
        size: 100,
      }),
    ),
  )
  await expect
    .element(panel().getByRole('button', { name: 'Retry download', exact: true }))
    .toBeVisible()
  await expect
    .element(panel().getByRole('button', { name: 'Run test', exact: true }))
    .toHaveAttribute('aria-disabled', 'true')
  expect(api.release).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: testResult().metadata.agent_id, lease_id: lease().lease_id },
  })
  expect(api.start).not.toHaveBeenCalled()
})
