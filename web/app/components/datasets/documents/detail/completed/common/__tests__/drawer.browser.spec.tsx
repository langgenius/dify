import { DrawerTitle } from '@langgenius/dify-ui/drawer'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CompletedDrawer } from '../drawer'

function ChunkDrawer() {
  const [chunk, setChunk] = useState<string>()
  return (
    <>
      <button type="button" onClick={() => setChunk('Chunk 1')}>
        Open chunk
      </button>
      <CompletedDrawer open={!!chunk} onClose={() => setChunk(undefined)} modal>
        <DrawerTitle>{chunk}</DrawerTitle>
      </CompletedDrawer>
    </>
  )
}

it('closes a modal drawer when its backdrop is pressed', async () => {
  await page.viewport(1280, 800)
  const screen = await render(<ChunkDrawer />)
  await screen.getByRole('button', { name: 'Open chunk' }).click()
  const dialog = screen.getByRole('dialog', { name: 'Chunk 1' })
  await expect.element(dialog).toBeVisible()

  await page.elementLocator(document.body).click({ position: { x: 10, y: 10 } })

  await expect.element(dialog).not.toBeInTheDocument()
})
