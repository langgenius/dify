import type { ComponentProps } from 'react'
import type { FileEntity } from '../../types'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
import ImageItem from '../image-item'

const file: FileEntity = {
  id: 'image-1',
  name: 'test.png',
  extension: 'png',
  mimeType: 'image/png',
  size: 1,
  progress: 100,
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

it('previews the selected image and removes it without reopening its preview', async () => {
  const user = userEvent.setup()
  const onRemove = vi.fn()
  render(<PreviewableItem file={file} showDeleteAction onRemove={onRemove} />)
  await user.click(screen.getByRole('img', { name: 'Preview' }))
  expect(screen.getByRole('dialog', { name: 'test.png' })).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
  expect(onRemove).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('exposes upload progress until the image has an uploaded identifier', () => {
  const { rerender } = render(<PreviewableItem file={{ ...file, progress: 50 }} />)
  expect(screen.getByRole('progressbar', { name: 'custom.uploading' })).toHaveAttribute(
    'aria-valuenow',
    '50',
  )
  rerender(<PreviewableItem file={{ ...file, progress: 50, uploadedId: 'uploaded-1' }} />)
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.remove' })).not.toBeInTheDocument()
})

it('supports keyboard activation for preview, remove, and retry actions', async () => {
  const user = userEvent.setup()
  const onRemove = vi.fn()
  const onReUpload = vi.fn()
  const { rerender } = render(<PreviewableItem file={file} showDeleteAction onRemove={onRemove} />)

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.view test.png' })).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(screen.getByRole('dialog', { name: 'test.png' })).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

  await user.tab()
  expect(screen.getByRole('button', { name: 'common.operation.remove' })).toHaveFocus()
  await user.keyboard(' ')
  expect(onRemove).toHaveBeenCalledExactlyOnceWith('image-1')

  rerender(<PreviewableItem file={{ ...file, progress: -1 }} onReUpload={onReUpload} />)
  const retryButton = screen.getByRole('button', { name: 'common.operation.retry' })
  retryButton.focus()
  await user.keyboard('{Enter}')
  expect(onReUpload).toHaveBeenCalledExactlyOnceWith('image-1')
})
