import type { FileEntity } from '../../types'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { mockFixtureImageFetch } from '@/test/image-fetch'
import ImageUploader from '../index'

const upload = vi.hoisted(() => vi.fn())
// boundary: fileUpload sends the image over XHR
vi.mock('@/app/components/base/file-uploader/utils', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/app/components/base/file-uploader/utils')>()),
  fileUpload: (options: unknown) => upload(options),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'files.upload.get': async () => ({
        image_file_batch_limit: 10,
        single_chunk_attachment_limit: 20,
        attachment_image_file_size_limit: 15,
      }),
    }),
  }
})
const files: FileEntity[] = ['first.png', 'second.png'].map((name, index) => ({
  id: `file-${index}`,
  name,
  extension: 'png',
  mimeType: 'image/png',
  progress: 100,
  uploadedId: `upload-${index}`,
  size: 1,
  base64Url: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
}))

it('opens the selected attachment and removes it without activating preview', async () => {
  const user = userEvent.setup()
  const onChange = vi.fn()
  render(
    <ImageUploader
      value={files}
      onChange={onChange}
      textArea={<textarea aria-label="Query" />}
      actionButton={<button type="button">Search</button>}
    />,
  )
  await user.click(screen.getAllByRole('img', { name: 'Preview' })[1]!)
  const preview = await screen.findByRole('dialog', { name: 'second.png' })
  await user.click(within(preview).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getAllByRole('button', { name: 'common.operation.remove' })[1]!)
  expect(onChange).toHaveBeenLastCalledWith([files[0]])
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('hides image controls for text-only retrieval while leaving the query and action available', () => {
  render(
    <ImageUploader
      value={files}
      onChange={vi.fn()}
      showUploader={false}
      textArea={<textarea aria-label="Query" />}
      actionButton={<button type="button">Search</button>}
    />,
  )
  expect(screen.getByRole('textbox', { name: 'Query' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Search' })).toBeInTheDocument()
  expect(screen.queryByRole('img', { name: 'Preview' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.remove' })).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: /datasetHitTesting.imageUploader.tooltip/ }),
  ).not.toBeInTheDocument()
})

it('uses visible text to name the empty upload button and switches to tooltip aria-label when icon-only', () => {
  const props = {
    onChange: vi.fn(),
    textArea: <textarea aria-label="Query" />,
    actionButton: <button type="button">Search</button>,
  }
  const { unmount } = render(<ImageUploader {...props} value={[]} />)

  const emptyTrigger = screen.getByRole('button', { name: /datasetHitTesting\.imageUploader\.tip/ })
  expect(emptyTrigger).not.toHaveAttribute('aria-label')
  expect(emptyTrigger.querySelector('div')).toBeNull()

  unmount()
  render(<ImageUploader {...props} value={files} />)
  expect(
    screen.getByRole('button', { name: /datasetHitTesting\.imageUploader\.tooltip/ }),
  ).toBeInTheDocument()
})

it('ignores images dropped during text-only retrieval', async () => {
  const onChange = vi.fn<(files: FileEntity[]) => void>()
  const props = {
    onChange,
    textArea: <textarea aria-label="Query" />,
    actionButton: <button type="button">Search</button>,
  }
  const { rerender } = render(<ImageUploader {...props} showUploader={false} />)
  // Synthetic drops exercise the OS file-data contract, not native drag gesture generation.
  const dropImage = (file: File) =>
    fireEvent.drop(screen.getByRole('textbox', { name: 'Query' }), {
      dataTransfer: {
        types: ['Files'],
        files: [file],
        items: [{ kind: 'file', webkitGetAsEntry: () => null, getAsFile: () => file }],
      },
    })
  dropImage(new File(['image'], 'ignored.png', { type: 'image/png' }))

  rerender(<ImageUploader {...props} />)
  const accepted = new File(['image'], 'accepted.png', { type: 'image/png' })
  dropImage(accepted)
  await waitFor(() => expect(upload).toHaveBeenCalledOnce())
  expect(upload.mock.lastCall![0].file).toBe(accepted)
  expect(onChange).toHaveBeenLastCalledWith([expect.objectContaining({ name: 'accepted.png' })])
})

beforeEach(() => {
  upload.mockReset()
  mockFixtureImageFetch()
})
