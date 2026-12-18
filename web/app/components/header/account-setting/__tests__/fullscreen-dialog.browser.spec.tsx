import {
  Dialog,
  DialogContent,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { visibleViewportScrims } from '@/test/overlay-scrims'
import { FullscreenDialog, FullscreenDialogContent } from '../fullscreen-dialog'

async function renderSettings() {
  const onClose = vi.fn()
  await page.viewport(1280, 900)
  await render(
    <>
      <button type="button" className="fixed inset-e-0 bottom-0 z-50">
        Toast action
      </button>
      <FullscreenDialog open onOpenChange={(open) => !open && onClose()}>
        <FullscreenDialogContent title="Settings">
          <Dialog>
            <DialogTrigger>Open confirmation</DialogTrigger>
            <DialogContent>
              <DialogTitle>Confirmation</DialogTitle>
            </DialogContent>
          </Dialog>
          <Dialog modal={false}>
            <DialogTrigger>Open panel</DialogTrigger>
            <DialogPortal>
              <DialogPopup className="fixed inset-y-0 inset-e-0 w-80">
                <DialogTitle>Panel</DialogTitle>
                <Dialog>
                  <DialogTrigger>Open panel confirmation</DialogTrigger>
                  <DialogContent>
                    <DialogTitle>Panel confirmation</DialogTitle>
                  </DialogContent>
                </Dialog>
              </DialogPopup>
            </DialogPortal>
          </Dialog>
        </FullscreenDialogContent>
      </FullscreenDialog>
    </>,
  )
  await expect.element(page.getByRole('dialog', { name: 'Settings' })).toBeVisible()
  expect(visibleViewportScrims()).toBe(0)
  return { onClose }
}

it('dims Settings once behind a nested modal dialog and removes the scrim when it closes', async () => {
  await renderSettings()

  await page.getByRole('button', { name: 'Open confirmation' }).click()
  await expect.element(page.getByRole('dialog', { name: 'Confirmation' })).toBeVisible()
  await expect.poll(visibleViewportScrims).toBe(1)

  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('dialog', { name: 'Confirmation' })).not.toBeInTheDocument()
  await expect.poll(visibleViewportScrims).toBe(0)
  await expect.element(page.getByRole('dialog', { name: 'Settings' })).toBeVisible()
})

it('dims Settings once behind a modal dialog opened from a nested non-modal panel', async () => {
  await renderSettings()

  await page.getByRole('button', { name: 'Open panel' }).click()
  await expect.element(page.getByRole('dialog', { name: 'Panel' })).toBeVisible()
  expect(visibleViewportScrims()).toBe(0)

  await page.getByRole('button', { name: 'Open panel confirmation' }).click()
  await expect.element(page.getByRole('dialog', { name: 'Panel confirmation' })).toBeVisible()
  await expect.poll(visibleViewportScrims).toBe(1)
})

it('stays open when a control layered above it, such as a toast, is pressed', async () => {
  const { onClose } = await renderSettings()

  await page.getByText('Toast action').click()

  await expect.element(page.getByRole('dialog', { name: 'Settings' })).toBeVisible()
  expect(onClose).not.toHaveBeenCalled()
})

it('keeps keyboard focus inside Settings', async () => {
  await renderSettings()
  const settings = page.getByRole('dialog', { name: 'Settings' }).element()
  await expect.poll(() => settings.contains(document.activeElement)).toBe(true)

  for (let step = 0; step < 6; step++) {
    await userEvent.keyboard('{Tab}')
    expect(settings.contains(document.activeElement)).toBe(true)
  }
})
