import type { FileEntity } from '../../types'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ImageItem from '../image-item'

const file: FileEntity = {
  id: 'image-1',
  name: 'photo.png',
  size: 10,
  extension: 'png',
  mimeType: 'image/png',
  progress: 50,
  base64Url: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
}

it('shows pending upload progress until the server assigns an uploaded ID', () => {
  const { rerender } = render(<ImageItem file={file} />)
  expect(screen.getByRole('progressbar', { name: 'custom.uploading' })).toHaveAttribute(
    'aria-valuenow',
    '50',
  )
  rerender(<ImageItem file={{ ...file, progress: 100, uploadedId: 'uploaded-1' }} />)
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
})

it('retries a failed upload with keyboard or click without opening its preview', async () => {
  const user = userEvent.setup()
  const onReUpload = vi.fn()
  const onPreview = vi.fn()
  render(
    <ImageItem file={{ ...file, progress: -1 }} onReUpload={onReUpload} onPreview={onPreview} />,
  )

  const retryButton = screen.getByRole('button', { name: 'common.operation.retry' })
  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.view photo.png' })).toHaveFocus()
  await user.tab()
  expect(retryButton).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(onReUpload).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(onPreview).not.toHaveBeenCalled()
})

it('opens preview and removes an image via keyboard activation', async () => {
  const user = userEvent.setup()
  const onPreview = vi.fn()
  const onRemove = vi.fn()
  render(
    <ImageItem
      file={{ ...file, progress: 100, uploadedId: 'uploaded-1' }}
      showDeleteAction
      onPreview={onPreview}
      onRemove={onRemove}
    />,
  )

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.view photo.png' })).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(onPreview).toHaveBeenCalledExactlyOnceWith('image-1')

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.remove' })).toHaveFocus()
  await user.keyboard(' ')
  expect(onRemove).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(onPreview).toHaveBeenCalledOnce()
})
