import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { createRef } from 'react'
import { render } from 'vitest-browser-react'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { TemplateDetailDialogContent } from '../template-detail-dialog'

// boundary: the remote iframe is a local document; host message handling and focus stay real.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const { localMarketplaceFrameLinks } = await import('@/test/marketplace-frame-links')
  return localMarketplaceFrameLinks(
    await importOriginal<typeof import('@/features/marketplace/links')>(),
  )
})

const template: MarketplaceTemplate = {
  id: 'template/one',
  template_name: 'Campaign planner',
  overview: '',
  icon: '',
  icon_background: '',
  icon_file_key: '',
  publisher_unique_handle: 'dify',
  usage_count: 0,
  categories: [],
}

it('installs once when a second request arrives during the closing animation', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const actionsRef = createRef<DialogActions>()
  const onInstall = vi.fn(() => actionsRef.current?.close())
  const screen = await render(
    <Dialog actionsRef={actionsRef}>
      <DialogTrigger>Open template</DialogTrigger>
      <TemplateDetailDialogContent template={template} onInstall={onInstall} />
    </Dialog>,
  )
  await screen.getByRole('button', { name: 'Open template' }).click()
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const requestInstall = () =>
    window.dispatchEvent(
      new MessageEvent('message', {
        data: { type: 'dify-marketplace:install-template', templateId: template.id },
        origin: 'null',
        source: popup.querySelector('iframe')!.contentWindow,
      }),
    )
  popup.addEventListener('transitionstart', (event) => {
    if (event.target === popup && popup.hasAttribute('data-ending-style')) requestInstall()
  })
  const closing = new Promise((resolve) =>
    popup.addEventListener('transitionstart', resolve, { once: true }),
  )

  requestInstall()

  await closing
  await expect.element(dialog).not.toBeInTheDocument()
  expect(onInstall).toHaveBeenCalledOnce()
})
