import type { FileEntity } from '../../types'
import {
  Drawer,
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { render } from 'vitest-browser-react'
import { TransferMethod } from '@/types/app'
import { FileItem } from '../file-item'

afterEach(() => {
  vi.restoreAllMocks()
})

it('allocates the local media resource while the preview is open and releases it on close', async () => {
  const createUrl = vi.spyOn(URL, 'createObjectURL')
  const revokeUrl = vi.spyOn(URL, 'revokeObjectURL')
  const file: FileEntity = {
    id: 'file-1',
    name: 'recording.wav',
    size: 2048,
    type: 'audio/wav',
    progress: 100,
    transferMethod: TransferMethod.local_file,
    supportFileType: 'document',
    uploadedId: 'uploaded-1',
    originalFile: new File(['recording'], 'recording.wav', { type: 'audio/wav' }),
  }
  const screen = await render(<FileItem file={file} canPreview />)
  const filename = screen.getByRole('button', { name: 'recording.wav' })
  expect(createUrl).not.toHaveBeenCalled()
  await filename.click()
  const dialog = screen.getByRole('dialog', { name: 'recording.wav' })
  const close = dialog.getByRole('button', { name: 'common.operation.close' })
  await expect.element(close).toHaveFocus()
  await expect.poll(() => createUrl.mock.results.length).toBe(1)
  const resource = createUrl.mock.results[0]!.value as string
  expect(revokeUrl.mock.calls.some(([url]) => url === resource)).toBe(false)
  await close.click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(() => revokeUrl.mock.calls.some(([url]) => url === resource)).toBe(true)
  await expect.element(filename).toHaveFocus()
})

it('paints the scrim on its backdrop across the viewport when opened inside a drawer', async () => {
  const file: FileEntity = {
    id: 'file-1',
    name: 'recording.wav',
    size: 2048,
    type: 'audio/wav',
    progress: 100,
    transferMethod: TransferMethod.local_file,
    supportFileType: 'document',
    uploadedId: 'uploaded-1',
    originalFile: new File(['recording'], 'recording.wav', { type: 'audio/wav' }),
  }
  const screen = await render(
    <Drawer defaultOpen swipeDirection="right">
      <DrawerPortal>
        <DrawerBackdrop className="bg-transparent" />
        <DrawerViewport>
          <DrawerPopup aria-label="Conversation details">
            <FileItem file={file} canPreview />
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>,
  )
  await screen.getByRole('button', { name: 'recording.wav' }).click()
  const dialog = screen.getByRole('dialog', { name: 'recording.wav' })
  await expect.element(dialog).toBeVisible()
  const painted = document
    .elementsFromPoint(1, 1)
    .find((element) => getComputedStyle(element).backgroundColor !== 'rgba(0, 0, 0, 0)')
  expect(painted?.parentElement).toBe(dialog.element().parentElement)
  expect(painted).not.toBe(dialog.element())
  expect(painted?.getAttribute('role')).toBe('presentation')
  expect(getComputedStyle(painted!).backgroundColor).toBe('oklab(0 0 0 / 0.8)')
})
