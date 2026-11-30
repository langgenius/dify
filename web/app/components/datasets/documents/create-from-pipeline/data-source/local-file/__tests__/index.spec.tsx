import type { FileResponse } from '@dify/contracts/api/console/files/types.gen'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createDataSourceStore } from '../../store'
import { DataSourceContext } from '../../store/provider'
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
    id: 'csv-file',
    name: 'data.csv',
    size: 3,
    extension: 'csv',
    mime_type: 'text/csv',
  } satisfies FileResponse)
})
afterEach(() => toast.dismiss())

it.each([true, false])(
  'previews a stored file and applies batch-upload availability (%s)',
  async (supportBatchUpload) => {
    const { user, store, file } = setup({ supportBatchUpload, existing: true })
    await user.click(screen.getByText('Guide.pdf'))
    expect(store.getState().currentLocalFile).toBe(file)
    const browse = screen.queryByRole('button', { name: 'datasetCreation.stepOne.uploader.browse' })
    if (supportBatchUpload) expect(browse).toBeInTheDocument()
    else expect(browse).not.toBeInTheDocument()
  },
)

it.each([
  { allowedExtensions: ['csv'], accept: '.csv', canUpload: true },
  { allowedExtensions: [], accept: '', canUpload: false },
])(
  'preserves the pipeline format override $allowedExtensions after supported formats load',
  async ({ allowedExtensions, accept, canUpload }) => {
    const { user, store, queryClient } = setup({ allowedExtensions })
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
    expect(input).toHaveAttribute('accept', accept)
    await waitFor(() =>
      expect(queryClient.getQueryData(consoleQuery.files.supportType.get.queryKey())).toEqual({
        allowed_extensions: ['pdf'],
      }),
    )
    expect(supportedFormats).toHaveBeenCalledOnce()
    expect(input).toHaveAttribute('accept', accept)
    await user.upload(input, new File(['row'], 'data.csv', { type: 'text/csv' }))
    if (canUpload) {
      await waitFor(() =>
        expect(store.getState().localFileList[0]).toMatchObject({
          file: { id: 'csv-file', name: 'data.csv' },
          progress: 100,
        }),
      )
      await user.click(screen.getByText('data.csv'))
      expect(store.getState().currentLocalFile?.id).toBe('csv-file')
      expect(upload).toHaveBeenCalledOnce()
    } else {
      expect(
        await screen.findByText('datasetCreation.stepOne.uploader.validation.typeError'),
      ).toBeVisible()
      expect(
        screen.queryByRole('button', { name: 'datasetCreation.stepOne.uploader.browse' }),
      ).not.toBeInTheDocument()
      expect(store.getState().localFileList).toEqual([])
      expect(upload).not.toHaveBeenCalled()
    }
  },
)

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
