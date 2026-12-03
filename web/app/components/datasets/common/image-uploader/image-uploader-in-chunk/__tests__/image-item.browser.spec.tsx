import type { FileEntity } from '../../types'
import { render } from 'vitest-browser-react'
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

it('previews an uploading image when clicked while the progress overlay is visible', async () => {
  const onPreview = vi.fn()
  const screen = await render(
    <div className="flex flex-wrap gap-2 py-1">
      <ImageItem file={file} onPreview={onPreview} />
    </div>,
  )

  await expect.element(screen.getByRole('progressbar', { name: 'custom.uploading' })).toBeVisible()
  await screen.getByRole('button', { name: 'common.operation.view photo.png' }).click()
  expect(onPreview).toHaveBeenCalledExactlyOnceWith('image-1')
})

it('retries a failed upload on click without triggering preview', async () => {
  const onReUpload = vi.fn()
  const onPreview = vi.fn()
  const screen = await render(
    <div className="flex flex-wrap gap-2 py-1">
      <ImageItem file={{ ...file, progress: -1 }} onReUpload={onReUpload} onPreview={onPreview} />
    </div>,
  )

  await screen.getByRole('button', { name: 'common.operation.retry' }).click()
  expect(onReUpload).toHaveBeenCalledExactlyOnceWith('image-1')
  expect(onPreview).not.toHaveBeenCalled()
})
