import type { FileEntity } from '../../types'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import ImageUploaderInChunk from '../index'

const { upload, error } = vi.hoisted(() => ({ upload: vi.fn(), error: vi.fn() }))
vi.mock('@/app/components/base/file-uploader/utils', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/app/components/base/file-uploader/utils')>()),
  fileUpload: (options: unknown) => upload(options),
}))
vi.mock('@/app/notifications', () => ({ toast: { error } }))

const savedFile = (id: string): FileEntity => ({
  id,
  name: `${id}.png`,
  extension: 'png',
  mimeType: 'image/png',
  size: 10,
  progress: 100,
  uploadedId: id,
})
function setup(files: FileEntity[] = []) {
  const user = userEvent.setup({ applyAccept: false })
  const onChange = vi.fn<(files: FileEntity[]) => void>()
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(
    consoleQuery.files.upload.get.queryOptions().queryKey,
    createFileUploadConfigFixture({
      image_file_batch_limit: 2,
      single_chunk_attachment_limit: 3,
      attachment_image_file_size_limit: 15,
    }),
  )
  renderWithConsoleQuery(<ImageUploaderInChunk value={files} onChange={onChange} />, {
    queryClient,
  })
  return { user, onChange, storedFiles: () => onChange.mock.lastCall?.[0] ?? files }
}
const input = () => document.querySelector<HTMLInputElement>('input[type="file"]')!
const image = (name = 'New.png') => new File(['image'], name, { type: 'image/png' })
beforeEach(() => {
  upload.mockReset()
  error.mockReset()
})

it('persists progress and server metadata for the selected image', async () => {
  const { user, storedFiles } = setup()
  const file = image()
  await user.upload(input(), file)
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
  const callbacks = upload.mock.lastCall![0]
  expect(callbacks.file).toBe(file)
  act(() => callbacks.onProgressCallback(53))
  expect(screen.getByRole('progressbar', { name: 'custom.uploading' })).toHaveAttribute(
    'aria-valuenow',
    '53',
  )
  act(() =>
    callbacks.onSuccessCallback({
      id: 'uploaded-id',
      extension: 'webp',
      mime_type: 'image/webp',
      size: 123,
    }),
  )
  expect(storedFiles()).toEqual([
    expect.objectContaining({
      name: 'New.png',
      uploadedId: 'uploaded-id',
      progress: 100,
      extension: 'webp',
      mimeType: 'image/webp',
      size: 123,
      base64Url: expect.stringMatching(/^data:image\/png;base64,/),
    }),
  ])
})

it('keeps a failed image available for retry and updates the same attachment', async () => {
  const { user, storedFiles } = setup([savedFile('existing')])
  const file = image()
  await user.upload(input(), file)
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
  act(() => upload.mock.lastCall![0].onErrorCallback(new Error('offline')))
  expect(storedFiles()[1]).toEqual(expect.objectContaining({ name: 'New.png', progress: -1 }))
  expect(error).toHaveBeenCalledWith('common.fileUploader.uploadFromComputerUploadError')
  // The legacy retry overlay has no role or accessible name.
  await user.click(document.querySelector('.bg-background-overlay-destructive')!)
  expect(storedFiles()[1]).toEqual(expect.objectContaining({ progress: 0 }))
  expect(upload.mock.lastCall![0].file).toBe(file)
  act(() => upload.mock.lastCall![0].onSuccessCallback({ id: 'retry-id' }))
  expect(storedFiles()).toEqual([
    expect.objectContaining({ id: 'existing', uploadedId: 'existing', progress: 100 }),
    expect.objectContaining({ uploadedId: 'retry-id', progress: 100 }),
  ])
  await user.click(screen.getAllByRole('button', { name: 'common.operation.remove' })[1]!)
  expect(storedFiles()).toEqual([
    expect.objectContaining({ id: 'existing', uploadedId: 'existing', progress: 100 }),
  ])
})

it.each([
  {
    reason: 'extension',
    makeFile: () => new File(['bad'], 'malware.exe'),
    expectedError: 'common.fileUploader.fileExtensionNotSupport',
  },
  {
    reason: 'size',
    makeFile: () => {
      const file = image()
      Object.defineProperty(file, 'size', { value: 16 * 1024 * 1024 })
      return file
    },
    expectedError: expect.stringContaining('dataset.imageUploader.fileSizeLimitExceeded'),
  },
])(
  'rejects an image with invalid $reason before uploading',
  async ({ makeFile, expectedError }) => {
    const { user } = setup()
    await user.upload(input(), makeFile())
    expect(error).toHaveBeenCalledWith(expectedError)
    expect(upload).not.toHaveBeenCalled()
  },
)

it('limits a selection to the configured batch size', async () => {
  const { user } = setup()
  const files = ['one', 'two', 'three'].map((name) => image(`${name}.png`))
  await user.upload(input(), files)
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(2))
  expect(upload.mock.calls.map(([options]) => options.file)).toEqual(files.slice(0, 2))
})

it('rejects a batch that would exceed the total attachment limit', async () => {
  const { user, storedFiles } = setup([savedFile('one'), savedFile('two')])
  await user.upload(input(), [image(), image('Other.png')])
  expect(error).toHaveBeenCalledWith(
    expect.stringContaining('datasetHitTesting.imageUploader.singleChunkAttachmentLimitTooltip'),
  )
  expect(upload).not.toHaveBeenCalled()
  expect(storedFiles()).toEqual([
    expect.objectContaining({ id: 'one' }),
    expect.objectContaining({ id: 'two' }),
  ])
})

it('reports a FileReader failure without adding an attachment', async () => {
  const read = vi.spyOn(FileReader.prototype, 'readAsDataURL').mockImplementation(function (
    this: FileReader,
  ) {
    this.dispatchEvent(new Event('error'))
  })
  try {
    const { user, onChange } = setup()
    await user.upload(input(), image())
    expect(error).toHaveBeenCalledWith('common.fileUploader.uploadFromComputerReadError')
    expect(upload).not.toHaveBeenCalled()
    expect(onChange).not.toHaveBeenCalled()
  } finally {
    read.mockRestore()
  }
})

// Synthetic drops exercise the OS file-data contract, not native drag gesture generation.
it.each([false, true])('uploads dropped files with file-entry support %s', async (hasEntry) => {
  setup()
  const file = image()
  fireEvent.drop(screen.getByText(/dataset.imageUploader.tip/), {
    dataTransfer: {
      types: ['Files'],
      files: [file],
      items: [
        {
          kind: 'file',
          getAsFile: () => file,
          webkitGetAsEntry: () =>
            hasEntry
              ? {
                  isFile: true,
                  isDirectory: false,
                  file: (callback: (file: File) => void) => callback(file),
                }
              : null,
        },
      ],
    },
  })
  await waitFor(() => expect(upload).toHaveBeenCalledWith(expect.objectContaining({ file })))
})
