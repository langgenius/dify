import {
  Drawer,
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import ImagePreviewer from '..'

const images = [
  {
    url: `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="teal" /></svg>')}`,
    name: 'chunk.svg',
    size: 1024,
  },
]

it('paints the scrim on its backdrop across the viewport when opened inside a drawer', async () => {
  await render(
    <Drawer defaultOpen swipeDirection="right">
      <DrawerPortal>
        <DrawerBackdrop className="bg-transparent" />
        <DrawerViewport>
          <DrawerPopup aria-label="Chunk details">
            <ImagePreviewer images={images} onClose={() => {}} />
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>,
  )
  const dialog = page.getByRole('dialog', { name: 'chunk.svg' })
  await expect.element(dialog).toBeVisible()
  const painted = document
    .elementsFromPoint(1, 1)
    .find((element) => getComputedStyle(element).backgroundColor !== 'rgba(0, 0, 0, 0)')
  const token = document.createElement('div')
  token.style.backgroundColor = 'var(--color-background-overlay-fullscreen)'
  document.body.append(token)
  onTestFinished(() => token.remove())
  expect(painted?.parentElement).toBe(dialog.element().parentElement)
  expect(painted).not.toBe(dialog.element())
  expect(painted?.getAttribute('role')).toBe('presentation')
  expect(getComputedStyle(painted!).backgroundColor).toBe(getComputedStyle(token).backgroundColor)
  expect(getComputedStyle(painted!).backdropFilter).toBe('blur(6px)')
})
