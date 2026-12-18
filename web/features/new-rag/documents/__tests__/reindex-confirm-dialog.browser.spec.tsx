import type { DialogActions } from '@langgenius/dify-ui/dialog'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useRef, useState } from 'react'
import { render } from 'vitest-browser-react'
import { ReindexConfirmDialogContent } from '../reindex-confirm-dialog'

// With its animations on, the popup is still on screen (and clickable) after it was closed.
beforeEach(() => vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false))
afterEach(() => vi.unstubAllGlobals())

// spec: knowledge-documents/confirm-pressed-twice
it('starts one reindex when confirm is pressed again while the dialog closes', async () => {
  const onConfirm = vi.fn()
  function Harness() {
    const [open, setOpen] = useState(true)
    const actionsRef = useRef<DialogActions>(null)
    return (
      <Dialog actionsRef={actionsRef} open={open} onOpenChange={setOpen}>
        <DialogContent>
          <ReindexConfirmDialogContent
            onConfirm={() => {
              actionsRef.current?.close()
              onConfirm()
            }}
          />
        </DialogContent>
      </Dialog>
    )
  }
  const screen = await render(<Harness />)
  const confirm = screen.getByRole('button', { name: 'knowledgeDocuments.reindexDocument' })
  await expect.element(confirm).toBeVisible()
  const button = confirm.element()
  if (!(button instanceof HTMLElement))
    throw new TypeError('The confirm button is not an HTML element')

  // Two presses are two events, with the first already rendered when the second arrives.
  button.click()
  await new Promise<void>((resolve) => queueMicrotask(resolve))
  expect(button.isConnected).toBe(true)
  button.click()

  expect(onConfirm).toHaveBeenCalledTimes(1)
})
