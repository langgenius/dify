import type { FileResponse } from '@dify/contracts/api/console/files/types.gen'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createDataSourceStore, DataSourceContext } from '../../store'
import LocalFile from '../index'

const upload = vi.hoisted(() =>
  vi.fn<typeof import('@/service/console').consoleClient.files.upload.post>(),
)
const supportedFormats = vi.hoisted(() => vi.fn(async () => ({ allowed_extensions: ['pdf'] })))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'files.upload.post': upload,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'files.supportType.get': supportedFormats,
    }),
  }
})

const setup = ({
  allowedExtensions = ['pdf'],
  supportBatchUpload = true,
  existing = false,
} = {}) => {
  const user = userEvent.setup({ applyAccept: false })
  const store = createDataSourceStore()
  const file = Object.assign(new File(['document'], 'Guide.pdf', { type: 'application/pdf' }), {
    id: 'file-1',
  })
  if (existing) store.getState().setLocalFileList([{ fileID: 'local-1', file, progress: 100 }])
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(
    consoleQuery.files.upload.get.queryKey(),
    createFileUploadConfigFixture(),
  )
  renderWithConsoleQuery(
    <DataSourceContext value={store}>
      <LocalFile allowedExtensions={allowedExtensions} supportBatchUpload={supportBatchUpload} />
      <AppToaster timeout={0} />
    </DataSourceContext>,
    { queryClient, systemFeatures: { deployment_edition: 'CLOUD' } },
  )
  return { user, store, queryClient, file }
}

beforeEach(() => {
  upload.mockReset().mockResolvedValue({
    id: 'hwpx-file',
    name: 'document.hwpx',
    size: 8,
    extension: 'hwpx',
    mime_type: 'application/octet-stream',
  } satisfies FileResponse)
})
afterEach(() => toast.dismiss())

async function setupAndPreviewStoredFile(supportBatchUpload: boolean) {
  const { user, store, file } = setup({ supportBatchUpload, existing: true })
  await user.click(screen.getByText('Guide.pdf'))
  expect(store.getState().currentLocalFile).toBe(file)
}

it('previews a stored file and keeps browse button available when batch upload is enabled', async () => {
  await setupAndPreviewStoredFile(true)
  expect(
    screen.getByRole('button', { name: 'datasetCreation.stepOne.uploader.browse' }),
  ).toBeInTheDocument()
})

it('previews a stored file and hides browse button when batch upload is disabled', async () => {
  await setupAndPreviewStoredFile(false)
  expect(
    screen.queryByRole('button', { name: 'datasetCreation.stepOne.uploader.browse' }),
  ).not.toBeInTheDocument()
})

async function setupWithFormatOverride(allowedExtensions: string[], expectedAccept: string) {
  const { user, store } = setup({ allowedExtensions })
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  expect(input).toHaveAttribute('accept', expectedAccept)
  expect(supportedFormats).not.toHaveBeenCalled()
  const file = new File(['document'], 'document.hwpx', { type: 'application/octet-stream' })
  await user.upload(input, file)
  return { user, store, input, file }
}

it('uses the pipeline format override to upload matching files without fetching default supported formats', async () => {
  const { user, store, file } = await setupWithFormatOverride(['hwpx'], '.hwpx')
  await waitFor(() =>
    expect(store.getState().localFileList[0]).toMatchObject({
      file: { id: 'hwpx-file', name: 'document.hwpx' },
      progress: 100,
    }),
  )
  await user.click(screen.getByText('document.hwpx'))
  expect(store.getState().currentLocalFile?.id).toBe('hwpx-file')
  expect(upload).toHaveBeenCalledExactlyOnceWith(
    { body: { file, source: 'knowledge_pipeline' } },
    { context: { onUploadProgress: expect.any(Function) } },
  )
})

it('disables uploading when pipeline format override is empty without fetching default supported formats', async () => {
  const { store, input } = await setupWithFormatOverride([], '')
  expect(input).toBeDisabled()
  expect(
    screen.queryByRole('button', { name: 'datasetCreation.stepOne.uploader.browse' }),
  ).not.toBeInTheDocument()
  expect(store.getState().localFileList).toEqual([])
  expect(upload).not.toHaveBeenCalled()
})

it('updates only the uploaded file and keeps other files through progress, success and removal', async () => {
  let resolve!: (value: FileResponse) => void
  upload.mockImplementationOnce(
    () =>
      new Promise((res) => {
        resolve = res
      }),
  )
  const { user, store } = setup({ existing: true })
  const [existing] = store.getState().localFileList
  await user.upload(
    document.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['new'], 'New.pdf', { type: 'application/pdf' }),
  )
  expect(store.getState().localFileList).toHaveLength(2)
  const onUploadProgress = upload.mock.lastCall![1]!.context!.onUploadProgress!
  act(() => onUploadProgress({ loaded: 53, total: 100 }))
  expect(store.getState().localFileList[1]?.progress).toBe(53)
  expect(store.getState().localFileList[0]).toEqual(existing)
  const uploaded = {
    id: 'server-new',
    name: 'New.pdf',
    size: 3,
    extension: 'pdf',
    mime_type: 'application/pdf',
  }
  await act(async () => resolve(uploaded))
  await waitFor(() =>
    expect(store.getState().localFileList[1]).toEqual({
      fileID: expect.any(String),
      file: uploaded,
      progress: 100,
    }),
  )
  await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[1]!)
  expect(store.getState().localFileList).toEqual([existing])
})

it('marks a failed upload without losing existing documents', async () => {
  upload.mockRejectedValueOnce(new Error('offline'))
  const { user, store } = setup({ existing: true })
  const [existing] = store.getState().localFileList
  await user.upload(
    document.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['new'], 'New.pdf', { type: 'application/pdf' }),
  )
  await waitFor(() => expect(store.getState().localFileList[1]?.progress).toBe(-2))
  expect(store.getState().localFileList[0]).toEqual(existing)
  expect(store.getState().localFileList[1]?.file.name).toBe('New.pdf')
})
