import * as React from 'react'
import { describe, expect, it, onTestFinished } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Drawer, DrawerPopup, DrawerPortal, DrawerTitle, DrawerViewport } from '../../drawer'
import { IconButton } from '../../icon-button'
import {
  createDialogHandle,
  Dialog,
  DialogBackdrop,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
  DialogViewport,
} from '../index'

describe('Dialog wrapper', () => {
  describe('Rendering', () => {
    it('should move focus to the requested initial target', async () => {
      const initialFocusRef = React.createRef<HTMLButtonElement>()
      const screen = await render(
        <Dialog open>
          <DialogContent initialFocus={initialFocusRef}>
            <DialogTitle>Dialog Title</DialogTitle>
            <button ref={initialFocusRef} type="button">
              Focus target
            </button>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('button', { name: 'Focus target' })).toHaveFocus()
    })

    it('should render dialog content when dialog is open', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogTitle>Dialog Title</DialogTitle>
            <DialogDescription>Dialog Description</DialogDescription>
          </DialogContent>
        </Dialog>,
      )

      await expect
        .element(screen.getByRole('dialog', { name: 'Dialog Title' }))
        .toHaveAccessibleDescription('Dialog Description')
    })

    it('should render the backdrop of a dialog opened from a non-modal dialog', async () => {
      const screen = await render(
        <Dialog open modal={false}>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <Dialog open>
                <DialogContent>
                  <DialogTitle>Confirm changes</DialogTitle>
                </DialogContent>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Confirm changes' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should not force a backdrop for a non-modal dialog opened from a non-modal dialog', async () => {
      const screen = await render(
        <Dialog open modal={false}>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <Dialog open modal={false}>
                <DialogPortal>
                  <DialogBackdrop data-testid="nested-backdrop" />
                  <DialogPopup>
                    <DialogTitle>Details</DialogTitle>
                  </DialogPopup>
                </DialogPortal>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Details' })).toBeVisible()
      expect(document.querySelector('[data-testid="nested-backdrop"]')).toBeNull()
    })

    it.each([false, 'trap-focus'] as const)(
      'should throw when DialogContent is rendered inside a Dialog with modal=%s',
      async (modal) => {
        await expect(
          render(
            <Dialog open modal={modal}>
              <DialogContent>
                <DialogTitle>Non-modal content</DialogTitle>
              </DialogContent>
            </Dialog>,
          ),
        ).rejects.toThrow('DialogContent requires a modal Dialog.')
      },
    )

    it('should render the backdrop of a dialog opened from a non-modal drawer', async () => {
      const screen = await render(
        <Drawer open modal={false} swipeDirection="right">
          <DrawerPortal>
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Inspector</DrawerTitle>
                <Dialog open>
                  <DialogContent>
                    <DialogTitle>Confirm changes</DialogTitle>
                  </DialogContent>
                </Dialog>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Confirm changes' })).toBeVisible()
      // The drawer's viewport is presentational too, so count painted backdrops only.
      await expect
        .poll(
          () =>
            document.querySelectorAll('[role="presentation"][data-open].bg-background-overlay')
              .length,
        )
        .toBe(1)
    })

    it('should render a single backdrop when a modal dialog nests another modal dialog inside a non-modal parent', async () => {
      const screen = await render(
        <Dialog open modal={false}>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <Dialog open>
                <DialogContent data-testid="middle-dialog">
                  <DialogTitle>Settings</DialogTitle>
                  <Dialog open>
                    <DialogContent>
                      <DialogTitle>Confirm reset</DialogTitle>
                    </DialogContent>
                  </Dialog>
                </DialogContent>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Confirm reset' })).toBeVisible()
      await expect
        .element(screen.getByTestId('middle-dialog'))
        .toHaveAttribute('data-nested-dialog-open')
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should render the backdrop of a dialog opened from a trap-focus dialog', async () => {
      const screen = await render(
        <Dialog open modal="trap-focus">
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <Dialog open>
                <DialogContent>
                  <DialogTitle>Confirm changes</DialogTitle>
                </DialogContent>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Confirm changes' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should render the backdrop of a dialog opened from a modal DialogPopup', async () => {
      const screen = await render(
        <Dialog open>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Settings</DialogTitle>
              <Dialog open>
                <DialogContent>
                  <DialogTitle>Edit member</DialogTitle>
                </DialogContent>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Edit member' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should render the backdrop of a dialog opened from a modal DialogPopup inside DialogContent', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogTitle>Settings</DialogTitle>
            <Dialog open>
              <DialogPortal>
                <DialogPopup>
                  <DialogTitle>Preview</DialogTitle>
                  <Dialog open>
                    <DialogContent>
                      <DialogTitle>Discard changes</DialogTitle>
                    </DialogContent>
                  </Dialog>
                </DialogPopup>
              </DialogPortal>
            </Dialog>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Discard changes' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(2)
    })

    it('should render the backdrop of a dialog opened inside the root of a closed dialog', async () => {
      const screen = await render(
        <Dialog>
          <DialogContent>
            <DialogTitle>Member details</DialogTitle>
          </DialogContent>
          <Dialog open>
            <DialogContent>
              <DialogTitle>Remove member</DialogTitle>
            </DialogContent>
          </Dialog>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Remove member' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should let an explicit forceRender of false keep the nested backdrop hidden', async () => {
      const screen = await render(
        <Dialog open modal={false}>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <Dialog open>
                <DialogPortal>
                  <DialogBackdrop id="nested-backdrop" forceRender={false} />
                  <DialogPopup>
                    <DialogTitle>Confirm changes</DialogTitle>
                  </DialogPopup>
                </DialogPortal>
              </Dialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Confirm changes' })).toBeVisible()
      expect(document.querySelector('#nested-backdrop')).toBeNull()
    })

    it('should connect a detached trigger to the dialog', async () => {
      const handle = createDialogHandle()
      const screen = await render(
        <React.Fragment>
          <DialogTrigger handle={handle}>Open dialog</DialogTrigger>
          <Dialog handle={handle}>
            <DialogContent>
              <DialogTitle>Detached dialog</DialogTitle>
            </DialogContent>
          </Dialog>
        </React.Fragment>,
      )

      await screen.getByRole('button', { name: 'Open dialog' }).click()

      await expect
        .element(screen.getByRole('dialog', { name: 'Detached dialog' }))
        .toBeInTheDocument()
    })

    it('should size the backdrop to the viewport rather than a document taller than it', async () => {
      const relativeBody = document.createElement('style')
      relativeBody.textContent = 'body { position: relative }'
      document.head.append(relativeBody)
      onTestFinished(() => relativeBody.remove())
      const screen = await render(
        <div>
          <div style={{ height: window.innerHeight * 3 }} />
          <Dialog open>
            <DialogPortal>
              <DialogBackdrop data-testid="dialog-backdrop" />
              <DialogPopup>
                <DialogTitle>Scrolled page</DialogTitle>
              </DialogPopup>
            </DialogPortal>
          </Dialog>
        </div>,
      )

      expect(document.body.scrollHeight).toBeGreaterThan(window.innerHeight)
      const backdrop = screen.getByTestId('dialog-backdrop').element()
      expect(backdrop.getBoundingClientRect().height).toBe(window.innerHeight)
    })
  })

  describe('Composition', () => {
    it('should compose an explicitly named IconButton as the close control', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogClose
              render={
                <IconButton
                  aria-label="Dismiss dialog"
                  size="lg"
                  className="absolute inset-e-6 top-6"
                >
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
            <span>Dialog body</span>
          </DialogContent>
        </Dialog>,
      )

      await expect
        .element(screen.getByRole('button', { name: 'Dismiss dialog' }))
        .toBeInTheDocument()
    })

    it('should close the dialog when the composed close control is activated', async () => {
      const screen = await render(
        <Dialog defaultOpen>
          <DialogContent>
            <DialogClose
              render={
                <IconButton
                  aria-label="Close dialog"
                  size="lg"
                  className="absolute inset-e-6 top-6"
                >
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
            <span>Dialog body</span>
          </DialogContent>
        </Dialog>,
      )

      await screen.getByRole('button', { name: 'Close dialog' }).click()

      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    })

    it('should preserve the disabled state of a composed close control', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogClose
              render={
                <IconButton
                  aria-label="Close dialog"
                  size="lg"
                  className="absolute inset-e-6 top-6"
                  disabled
                >
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
            <span>Dialog body</span>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('button', { name: 'Close dialog' })).toBeDisabled()
    })
  })

  describe('Header', () => {
    it('should reserve enough height for the header close button when the title is visually hidden', async () => {
      const onBodyClick = vi.fn()
      const screen = await render(
        <Dialog defaultOpen>
          <DialogContent>
            <DialogHeader data-testid="dialog-header">
              <DialogTitle className="sr-only">About Dify</DialogTitle>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
            <DialogBody data-testid="dialog-body">
              <button type="button" onClick={onBodyClick} className="h-12 w-full">
                Top body action
              </button>
            </DialogBody>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'About Dify' })).toBeVisible()

      const headerRect = screen.getByTestId('dialog-header').element().getBoundingClientRect()
      const closeButton = screen.getByRole('button', { name: 'Close dialog' })
      const closeRect = closeButton.element().getBoundingClientRect()
      const bodyRect = screen.getByTestId('dialog-body').element().getBoundingClientRect()

      expect(headerRect.height).toBeGreaterThanOrEqual(52)
      expect(headerRect.height).toBeGreaterThanOrEqual(closeRect.bottom - headerRect.top)
      expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
      expect(headerRect.bottom).toBeLessThanOrEqual(bodyRect.top)

      await closeButton.click({ position: { x: 16, y: 28 } })
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      expect(onBodyClick).not.toHaveBeenCalled()
    })

    it('should keep visible single-line title height unchanged with a close button', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogHeader data-testid="dialog-header">
              <DialogTitle>Rename app</DialogTitle>
            </DialogHeader>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Rename app' })).toBeVisible()
      const withoutCloseRect = screen.getByTestId('dialog-header').element().getBoundingClientRect()

      await screen.rerender(
        <Dialog open>
          <DialogContent>
            <DialogHeader data-testid="dialog-header">
              <DialogTitle>Rename app</DialogTitle>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
          </DialogContent>
        </Dialog>,
      )

      const withCloseRect = screen.getByTestId('dialog-header').element().getBoundingClientRect()
      const closeRect = screen
        .getByRole('button', { name: 'Close dialog' })
        .element()
        .getBoundingClientRect()

      expect(withCloseRect.height).toBe(withoutCloseRect.height)
      expect(withCloseRect.height).toBeGreaterThan(52)
      expect(closeRect.bottom).toBeLessThanOrEqual(withCloseRect.bottom)
    })

    it('should not reserve close-button height when the header has a visually hidden title and no close button', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogHeader data-testid="dialog-header">
              <DialogTitle className="sr-only">About Dify</DialogTitle>
            </DialogHeader>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'About Dify' })).toBeVisible()

      const headerRect = screen.getByTestId('dialog-header').element().getBoundingClientRect()
      expect(headerRect.height).toBe(36)
    })

    it('should position the close button relative to DialogHeader rather than DialogContent', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <div className="h-10 shrink-0">Banner</div>
            <DialogHeader data-testid="dialog-header">
              <DialogTitle>Settings</DialogTitle>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
          </DialogContent>
        </Dialog>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Settings' })).toBeVisible()

      const headerRect = screen.getByTestId('dialog-header').element().getBoundingClientRect()
      const closeRect = screen
        .getByRole('button', { name: 'Close dialog' })
        .element()
        .getBoundingClientRect()

      expect(closeRect.top).toBeGreaterThanOrEqual(headerRect.top)
      expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
    })
  })

  describe('User flows', () => {
    it('should open from a trigger, close via DialogClose, and restore focus to the trigger', async () => {
      const screen = await render(
        <Dialog>
          <DialogTrigger render={<Button />}>Start onboarding</DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Welcome to Dify</DialogTitle>
              <DialogDescription>
                Setup takes about a minute and prepares your default models, datasets and API keys.
              </DialogDescription>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
            <DialogBody>
              <p>Connect a model provider</p>
            </DialogBody>
            <DialogFooter>
              <DialogClose render={<Button />}>Skip for now</DialogClose>
              <Button variant="primary">Start setup</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>,
      )

      const trigger = screen.getByRole('button', { name: 'Start onboarding' })
      await trigger.click()
      const dialog = screen.getByRole('dialog', { name: 'Welcome to Dify' })
      await expect.element(dialog).toBeVisible()
      await expect.element(dialog).toHaveAccessibleDescription(/Setup takes about a minute/)

      await screen.getByRole('button', { name: 'Skip for now' }).click()
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('should scroll long content inside DialogBody while keeping the dialog surface fixed', async () => {
      const notes = Array.from({ length: 24 }, (_, index) => ({
        id: `improvement-${index + 1}`,
        title: `Improvement #${index + 1}`,
      }))

      const screen = await render(
        <Dialog>
          <DialogTrigger render={<Button />}>Review release notes</DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Release notes</DialogTitle>
              <DialogDescription>Highlights from the latest workspace update.</DialogDescription>
              <DialogHeaderCloseButton aria-label="Close dialog" />
            </DialogHeader>
            <DialogBody role="region" aria-label="Release notes" tabIndex={0}>
              <ol className="flex flex-col gap-3">
                {notes.map((note) => (
                  <li key={note.id} className="p-3">
                    <h3>{note.title}</h3>
                    <p>Refined workflow behavior so long content overflows and scrolls.</p>
                  </li>
                ))}
              </ol>
            </DialogBody>
            <DialogFooter>
              <DialogClose render={<Button />}>Close</DialogClose>
            </DialogFooter>
          </DialogContent>
        </Dialog>,
      )

      await screen.getByRole('button', { name: 'Review release notes' }).click()
      const dialog = screen.getByRole('dialog', { name: 'Release notes' })
      const region = screen.getByRole('region', { name: 'Release notes' })
      await expect
        .poll(() => region.element().scrollHeight > region.element().clientHeight)
        .toBe(true)
      expect(dialog.element().scrollHeight).toBe(dialog.element().clientHeight)

      region.element().scrollTop = region.element().scrollHeight
      expect(region.element().scrollTop).toBeGreaterThan(0)
      expect(dialog.element().scrollTop).toBe(0)
    })

    it('should scroll DialogViewport when using explicit portal and popup anatomy', async () => {
      const notes = Array.from({ length: 24 }, (_, index) => ({
        id: `change-${index + 1}`,
        title: `Improvement #${index + 1}`,
      }))

      const screen = await render(
        <Dialog>
          <DialogTrigger render={<Button />}>Read the full changelog</DialogTrigger>
          <DialogPortal>
            <DialogBackdrop />
            <DialogViewport className="overflow-y-auto">
              <DialogPopup className="mx-auto my-16 w-120 max-w-[calc(100vw-2rem)] rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl">
                <DialogHeader>
                  <DialogTitle>Changelog</DialogTitle>
                  <DialogDescription>
                    Every improvement shipped since the last release.
                  </DialogDescription>
                  <DialogHeaderCloseButton aria-label="Close dialog" />
                </DialogHeader>
                <DialogBody>
                  <ol className="flex flex-col gap-3">
                    {notes.map((note) => (
                      <li key={note.id} className="p-3">
                        <h3>{note.title}</h3>
                        <p>Refined workflow behavior so long content overflows.</p>
                      </li>
                    ))}
                  </ol>
                </DialogBody>
                <DialogFooter>
                  <DialogClose render={<Button />}>Close</DialogClose>
                </DialogFooter>
              </DialogPopup>
            </DialogViewport>
          </DialogPortal>
        </Dialog>,
      )

      await screen.getByRole('button', { name: 'Read the full changelog' }).click()
      const dialog = screen.getByRole('dialog', { name: 'Changelog' })
      await expect.element(dialog).toBeVisible()
      const viewport = dialog.element().parentElement as HTMLElement
      await expect.poll(() => viewport.scrollHeight > viewport.clientHeight).toBe(true)
      expect(dialog.element().scrollHeight).toBe(dialog.element().clientHeight)
      expect(dialog.element().getBoundingClientRect().top).toBeGreaterThan(0)

      viewport.scrollTop = viewport.scrollHeight
      await expect.poll(() => dialog.element().getBoundingClientRect().top < 0).toBe(true)
      expect(dialog.element().scrollTop).toBe(0)
    })
  })

  describe('accessibility', () => {
    it('should have no violations in light and dark themes when open', async () => {
      await expectA11yThemes({
        render: () => (
          <Dialog defaultOpen>
            <DialogTrigger render={<Button />}>Start onboarding</DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Welcome to Dify</DialogTitle>
                <DialogDescription>
                  Setup takes about a minute and prepares your default models, datasets and API
                  keys.
                </DialogDescription>
                <DialogHeaderCloseButton aria-label="Close dialog" />
              </DialogHeader>
              <DialogBody>
                <ol className="list-inside list-decimal space-y-1 system-sm-regular text-text-secondary">
                  <li>Connect a model provider</li>
                  <li>Import your first knowledge base</li>
                  <li>Create an API key for your app</li>
                </ol>
              </DialogBody>
              <DialogFooter>
                <DialogClose render={<Button />}>Skip for now</DialogClose>
                <Button variant="primary">Start setup</Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        ),
        play: async ({ screen }) => {
          await expect
            .element(screen.getByRole('dialog', { name: 'Welcome to Dify' }))
            .toBeVisible()
        },
      })
    })
  })
})
