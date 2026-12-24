import type { FileEntity } from '../../types'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FileList } from '../file-list'

const file: FileEntity = {
  id: 'file-1',
  name: 'photo.png',
  size: 4096,
  type: 'image/png',
  progress: 100,
  transferMethod: 'local_file',
  supportFileType: 'image',
  uploadedId: 'uploaded-1',
  base64Url:
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=',
}

describe('FileImageItem pointer interaction', () => {
  it('keeps the preview clickable when the download action is visible', async () => {
    const screen = await render(<FileList files={[file]} showDownloadAction />)
    const preview = screen.getByRole('button', { name: 'common.operation.view photo.png' })
    const download = screen.getByRole('button', { name: 'common.operation.download' })

    await preview.hover()
    await expect.element(download).toBeVisible()
    await preview.click()

    await expect.element(page.getByRole('dialog')).toBeVisible()
  })

  it('moves through the images of one message and skips its other files', async () => {
    const document: FileEntity = {
      ...file,
      id: 'doc',
      name: 'notes.pdf',
      supportFileType: 'document',
    }
    await render(
      <FileList files={[file, document, { ...file, id: 'file-2', name: 'chart.png' }]} />,
    )
    await page.getByRole('button', { name: 'common.operation.view photo.png' }).click()
    await expect.element(page.getByRole('dialog', { name: 'photo.png' })).toBeVisible()
    await page.getByRole('button', { name: 'common.lightbox.next' }).click()
    await expect.element(page.getByRole('dialog', { name: 'chart.png' })).toBeVisible()
    await expect.element(page.getByRole('button', { name: 'common.lightbox.next' })).toBeDisabled()
  })

  it('opens the pressed image when remote files arrive without an ID', async () => {
    // The API sends `related_id: null` for a file built from an external URL.
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const remote = ['first.png', 'second.png'].map((name) => ({
      ...file,
      name,
      id: null as unknown as string,
      size: -1,
    }))
    await render(<FileList files={remote} />)
    await page.getByRole('button', { name: 'common.operation.view second.png' }).click()
    await expect.element(page.getByRole('dialog', { name: 'second.png' })).toBeVisible()
    await expect.element(page.getByText(/bytes/)).not.toBeInTheDocument()
  })
})
