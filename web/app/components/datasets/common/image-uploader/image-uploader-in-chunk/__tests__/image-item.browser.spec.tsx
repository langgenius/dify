import type { ComponentProps } from 'react'
import type { FileEntity } from '../../types'
import { render } from 'vitest-browser-react'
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

it('previews an uploading image when clicked while the progress overlay is visible', async () => {
  const screen = await render(
    <div className="flex flex-wrap gap-2 py-1">
      <PreviewableItem file={file} />
    </div>,
  )

  await expect.element(screen.getByRole('progressbar', { name: 'custom.uploading' })).toBeVisible()
  await screen.getByRole('button', { name: 'common.operation.view photo.png' }).click()
  await expect.element(screen.getByRole('dialog', { name: 'photo.png' })).toBeVisible()
})

it('retries a failed upload on click without triggering preview', async () => {
  const onReUpload = vi.fn()
  const screen = await render(
    <div className="flex flex-wrap gap-2 py-1">
      <PreviewableItem file={{ ...file, progress: -1 }} onReUpload={onReUpload} />
    </div>,
  )

  await screen.getByRole('button', { name: 'common.operation.retry' }).click()
  expect(onReUpload).toHaveBeenCalledExactlyOnceWith('image-1')
  await expect.element(screen.getByRole('dialog', { name: 'photo.png' })).not.toBeInTheDocument()
})
