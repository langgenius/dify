import type { ComponentProps } from 'react'
import type { FileEntity } from '../../types'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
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

function PreviewableItem(props: ComponentProps<typeof ImageItem>) {
  const { id, name, base64Url = '' } = props.file
  return (
    <Lightbox items={[{ value: id, src: base64Url, name }]}>
      <ImageItem {...props} />
      <LightboxContent />
    </Lightbox>
  )
}

it('shows pending upload progress until the server assigns an uploaded ID', () => {
  const { rerender } = render(<PreviewableItem file={file} />)
  expect(screen.getByRole('progressbar', { name: 'custom.uploading' })).toHaveAttribute(
    'aria-valuenow',
    '50',
  )
  rerender(<PreviewableItem file={{ ...file, progress: 100, uploadedId: 'uploaded-1' }} />)
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
})

it('retries a failed upload with keyboard or click without opening its preview', async () => {
  const user = userEvent.setup()
  const onReUpload = vi.fn()
  render(<PreviewableItem file={{ ...file, progress: -1 }} onReUpload={onReUpload} />)

  const retryButton = screen.getByRole('button', { name: 'common.operation.retry' })
  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.view photo.png' })).toHaveFocus()
  await user.tab()
  expect(retryButton).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(onReUpload).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('opens preview and removes an image via keyboard activation', async () => {
  const user = userEvent.setup()
  const onRemove = vi.fn()
  render(
    <PreviewableItem
      file={{ ...file, progress: 100, uploadedId: 'uploaded-1' }}
      showDeleteAction

      onRemove={onRemove}
    />,
  )

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.view photo.png' })).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(screen.getByRole('dialog', { name: 'photo.png' })).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.remove' })).toHaveFocus()
  await user.keyboard(' ')
  expect(onRemove).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
