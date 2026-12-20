import { describe, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { IconButton } from '../../icon-button'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '../index'

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

describe('Drawer wrapper', () => {
  describe('User Interactions', () => {
    it('should open a portalled drawer and close it with a composed close button', async () => {
      const screen = await render(
        <Drawer>
          <DrawerTrigger>Open settings</DrawerTrigger>
          <DrawerPortal>
            <DrawerBackdrop data-testid="drawer-backdrop" />
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Settings</DrawerTitle>
                <DrawerDescription>Configure the current workspace.</DrawerDescription>
                <DrawerContent>
                  <p>Workspace controls</p>
                  <DrawerClose
                    render={
                      <IconButton aria-label="Close drawer" size="lg">
                        <span aria-hidden="true" className="i-ri-close-line size-4" />
                      </IconButton>
                    }
                  />
                </DrawerContent>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      expect(document.body.querySelector('[role="dialog"]')).not.toBeInTheDocument()

      await screen.getByRole('button', { name: 'Open settings' }).click()

      await vi.waitFor(() => {
        expect(document.body.querySelector('[role="dialog"]')).toBeInTheDocument()
      })

      const dialog = asHTMLElement(document.body.querySelector('[role="dialog"]')!)
      expect(document.body).toContainElement(dialog)
      expect(screen.container).not.toContainElement(dialog)
      await expect
        .element(screen.getByRole('dialog', { name: 'Settings' }))
        .toHaveAccessibleDescription('Configure the current workspace.')
      await expect.element(screen.getByText('Workspace controls')).toBeInTheDocument()
      await expect.element(screen.getByTestId('drawer-backdrop')).toBeInTheDocument()

      await screen.getByRole('button', { name: 'Close drawer' }).click()

      await vi.waitFor(() => {
        expect(document.body.querySelector('[role="dialog"]')).not.toBeInTheDocument()
      })
    })
  })

  describe('Motion', () => {
    it('should end a fast swipe release sooner than another close, with the backdrop in step', async () => {
      const flags = globalThis as typeof globalThis & { BASE_UI_ANIMATIONS_DISABLED: boolean }
      const animationsDisabled = flags.BASE_UI_ANIMATIONS_DISABLED
      flags.BASE_UI_ANIMATIONS_DISABLED = false
      onTestFinished(() => {
        flags.BASE_UI_ANIMATIONS_DISABLED = animationsDisabled
      })
      const screen = await render(
        <Drawer swipeDirection="right">
          <DrawerTrigger>Open settings</DrawerTrigger>
          <DrawerPortal>
            <DrawerBackdrop data-testid="drawer-backdrop" />
            <DrawerViewport>
              <DrawerPopup data-testid="drawer-popup">
                <DrawerTitle>Settings</DrawerTitle>
                <DrawerClose>Close</DrawerClose>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )
      const popup = () => document.querySelector<HTMLElement>('[data-testid="drawer-popup"]')
      const backdrop = () => document.querySelector<HTMLElement>('[data-testid="drawer-backdrop"]')
      const open = async () => {
        await screen.getByRole('button', { name: 'Open settings' }).click()
        await vi.waitFor(() => expect(popup()).toHaveAttribute('data-open'))
        await vi.waitFor(() => expect(popup()).not.toHaveAttribute('data-starting-style'))
        await vi.waitFor(() => expect(popup()!.getAnimations()).toHaveLength(0))
      }
      const exitDurations = async () => {
        await vi.waitFor(() => expect(popup()).toHaveAttribute('data-ending-style'))
        const durations = [popup()!, backdrop()!].map((element) =>
          Number.parseFloat(getComputedStyle(element).transitionDuration),
        )
        await vi.waitFor(() => expect(popup()).not.toBeInTheDocument())
        return durations
      }

      await open()
      const element = popup()!
      const { left, top, height } = element.getBoundingClientRect()
      const y = top + height / 2
      const pointer = {
        pointerId: 1,
        pointerType: 'mouse',
        isPrimary: true,
        bubbles: true,
        button: 0,
      }
      element.dispatchEvent(
        new PointerEvent('pointerdown', { ...pointer, buttons: 1, clientX: left + 20, clientY: y }),
      )
      for (let step = 1; step <= 6; step++) {
        element.dispatchEvent(
          new PointerEvent('pointermove', {
            ...pointer,
            buttons: 1,
            clientX: left + 20 + step * 60,
            clientY: y,
          }),
        )
      }
      element.dispatchEvent(
        new PointerEvent('pointerup', { ...pointer, buttons: 0, clientX: left + 380, clientY: y }),
      )
      const [swipePopupDuration, swipeBackdropDuration] = await exitDurations()

      await open()
      await screen.getByRole('button', { name: 'Close' }).click()
      const [closeDuration] = await exitDurations()

      expect(swipePopupDuration).toBeLessThan(closeDuration!)
      expect(swipeBackdropDuration).toBe(swipePopupDuration)
    })
  })

  describe('Rendering', () => {
    it('should render the backdrop of a modal drawer opened from a non-modal drawer', async () => {
      const screen = await render(
        <Drawer open modal={false} swipeDirection="right">
          <DrawerPortal>
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Inspector</DrawerTitle>
                <Drawer open swipeDirection="right">
                  <DrawerPortal>
                    <DrawerBackdrop data-testid="nested-backdrop" />
                    <DrawerViewport>
                      <DrawerPopup>
                        <DrawerTitle>Endpoint settings</DrawerTitle>
                      </DrawerPopup>
                    </DrawerViewport>
                  </DrawerPortal>
                </Drawer>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Endpoint settings' })).toBeVisible()
      await expect.element(screen.getByTestId('nested-backdrop')).toBeInTheDocument()
    })

    it('should let an explicit forceRender of false keep the nested drawer backdrop hidden', async () => {
      const screen = await render(
        <Drawer open modal={false} swipeDirection="right">
          <DrawerPortal>
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Inspector</DrawerTitle>
                <Drawer open swipeDirection="right">
                  <DrawerPortal>
                    <DrawerBackdrop forceRender={false} data-testid="nested-backdrop" />
                    <DrawerViewport>
                      <DrawerPopup>
                        <DrawerTitle>Endpoint settings</DrawerTitle>
                      </DrawerPopup>
                    </DrawerViewport>
                  </DrawerPortal>
                </Drawer>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Endpoint settings' })).toBeVisible()
      expect(document.querySelector('[data-testid="nested-backdrop"]')).toBeNull()
    })

    it('should render only the parent backdrop when a modal drawer opens inside a modal drawer', async () => {
      const screen = await render(
        <Drawer open swipeDirection="right">
          <DrawerPortal>
            <DrawerBackdrop data-testid="parent-backdrop" />
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Parent drawer</DrawerTitle>
                <Drawer open swipeDirection="right">
                  <DrawerPortal>
                    <DrawerBackdrop data-testid="nested-backdrop" />
                    <DrawerViewport>
                      <DrawerPopup>
                        <DrawerTitle>Nested drawer</DrawerTitle>
                      </DrawerPopup>
                    </DrawerViewport>
                  </DrawerPortal>
                </Drawer>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      await expect.element(screen.getByRole('dialog', { name: 'Nested drawer' })).toBeVisible()
      await expect.element(screen.getByTestId('parent-backdrop')).toBeInTheDocument()
      expect(document.querySelector('[data-testid="nested-backdrop"]')).toBeNull()
    })

    it('should size the backdrop to the viewport rather than a document taller than it', async () => {
      const relativeBody = document.createElement('style')
      relativeBody.textContent = 'body { position: relative }'
      document.head.append(relativeBody)
      onTestFinished(() => relativeBody.remove())
      const screen = await render(
        <div>
          <div style={{ height: window.innerHeight * 3 }} />
          <Drawer open>
            <DrawerPortal>
              <DrawerBackdrop data-testid="drawer-backdrop" />
              <DrawerViewport>
                <DrawerPopup>
                  <DrawerTitle>Scrolled page</DrawerTitle>
                </DrawerPopup>
              </DrawerViewport>
            </DrawerPortal>
          </Drawer>
        </div>,
      )

      expect(document.body.scrollHeight).toBeGreaterThan(window.innerHeight)
      const backdrop = screen.getByTestId('drawer-backdrop').element()
      expect(backdrop.getBoundingClientRect().height).toBe(window.innerHeight)
    })
  })

  describe('accessibility', () => {
    it('should have no violations in light and dark themes when open', async () => {
      await expectA11yThemes({
        render: () => (
          <Drawer defaultOpen swipeDirection="right">
            <DrawerTrigger className="rounded-lg border border-divider-subtle bg-components-button-secondary-bg px-3 py-1.5 text-sm text-text-secondary">
              Open drawer
            </DrawerTrigger>
            <DrawerPortal>
              <DrawerBackdrop />
              <DrawerViewport>
                <DrawerPopup>
                  <DrawerContent>
                    <div className="flex shrink-0 items-start justify-between gap-4 px-6 pt-6 pb-4">
                      <div className="min-w-0">
                        <DrawerTitle className="text-lg/6 font-semibold text-text-primary">
                          Workspace settings
                        </DrawerTitle>
                        <DrawerDescription className="mt-1 text-sm/5 text-text-tertiary">
                          Review the key runtime defaults for this workspace.
                        </DrawerDescription>
                      </div>
                      <DrawerClose
                        render={
                          <IconButton className="shrink-0" aria-label="Close drawer" size="lg">
                            <span aria-hidden="true" className="i-ri-close-line size-4" />
                          </IconButton>
                        }
                      />
                    </div>
                    <div className="px-6 pb-6 text-sm text-text-secondary">
                      <p>Production model: gpt-4.1</p>
                    </div>
                  </DrawerContent>
                </DrawerPopup>
              </DrawerViewport>
            </DrawerPortal>
          </Drawer>
        ),
        play: async ({ screen }) => {
          await expect
            .element(screen.getByRole('dialog', { name: 'Workspace settings' }))
            .toBeVisible()
        },
      })
    })
  })
})
