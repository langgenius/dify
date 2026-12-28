import type { AlertDialogActions } from '../index'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Dialog, DialogPopup, DialogPortal, DialogTitle } from '../../dialog'
import { Drawer, DrawerPopup, DrawerPortal, DrawerTitle, DrawerViewport } from '../../drawer'
import { Field, FieldLabel } from '../../field'
import { Input } from '../../input'
import {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  createAlertDialogHandle,
} from '../index'

describe('AlertDialog wrapper', () => {
  describe('Props', () => {
    it('should move focus to the requested initial target', async () => {
      const initialFocusRef = React.createRef<HTMLButtonElement>()
      const screen = await render(
        <AlertDialog open>
          <AlertDialogContent initialFocus={initialFocusRef}>
            <AlertDialogTitle>Title</AlertDialogTitle>
            <button ref={initialFocusRef} type="button">
              Focus target
            </button>
          </AlertDialogContent>
        </AlertDialog>,
      )

      await expect.element(screen.getByRole('button', { name: 'Focus target' })).toHaveFocus()
    })

    it('should not render a close button by default', async () => {
      const screen = await render(
        <AlertDialog open>
          <AlertDialogContent>
            <AlertDialogTitle>Title</AlertDialogTitle>
          </AlertDialogContent>
        </AlertDialog>,
      )

      expect(() => screen.getByRole('button', { name: 'Close' }).element()).toThrow()
    })
  })

  describe('Nesting', () => {
    it('should render the backdrop of an alert dialog opened from a non-modal drawer', async () => {
      const screen = await render(
        <Drawer open modal={false} swipeDirection="right">
          <DrawerPortal>
            <DrawerViewport>
              <DrawerPopup>
                <DrawerTitle>Plugin details</DrawerTitle>
                <AlertDialog open>
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle>Remove endpoint?</AlertDialogTitle>
                    </AlertDialogHeader>
                  </AlertDialogContent>
                </AlertDialog>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>,
      )

      await expect
        .element(screen.getByRole('alertdialog', { name: 'Remove endpoint?' }))
        .toBeVisible()
      // The drawer's viewport is presentational too, so count painted backdrops only.
      await expect
        .poll(
          () =>
            document.querySelectorAll('[role="presentation"][data-open].bg-background-overlay')
              .length,
        )
        .toBe(1)
    })

    it('should render the backdrop of an alert dialog opened from a non-modal dialog', async () => {
      const screen = await render(
        <Dialog open modal={false}>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Inspector</DialogTitle>
              <AlertDialog open>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Delete endpoint?</AlertDialogTitle>
                  </AlertDialogHeader>
                </AlertDialogContent>
              </AlertDialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect
        .element(screen.getByRole('alertdialog', { name: 'Delete endpoint?' }))
        .toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })
  })

  describe('Nesting in modal surfaces', () => {
    it('should render the backdrop of an alert dialog opened from a modal DialogPopup', async () => {
      const screen = await render(
        <Dialog open>
          <DialogPortal>
            <DialogPopup>
              <DialogTitle>Settings</DialogTitle>
              <AlertDialog open>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Delete key?</AlertDialogTitle>
                  </AlertDialogHeader>
                </AlertDialogContent>
              </AlertDialog>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      await expect.element(screen.getByRole('alertdialog', { name: 'Delete key?' })).toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })

    it('should share its backdrop with a dialog opened from its content', async () => {
      const screen = await render(
        <AlertDialog open>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete key?</AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialog open>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Apps still use it</AlertDialogTitle>
                </AlertDialogHeader>
              </AlertDialogContent>
            </AlertDialog>
          </AlertDialogContent>
        </AlertDialog>,
      )

      await expect
        .element(screen.getByRole('alertdialog', { name: 'Apps still use it' }))
        .toBeVisible()
      await expect
        .poll(() => document.querySelectorAll('[role="presentation"][data-open]').length)
        .toBe(1)
    })
  })

  describe('Dismissal', () => {
    it('should remain open when the user clicks outside the alert dialog', async () => {
      const screen = await render(
        <AlertDialog defaultOpen>
          <AlertDialogContent>
            <AlertDialogTitle>Delete project?</AlertDialogTitle>
            <AlertDialogDescription>This action cannot be undone.</AlertDialogDescription>
            <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
          </AlertDialogContent>
        </AlertDialog>,
      )

      await userEvent.click(document.body)

      await expect
        .element(screen.getByRole('alertdialog', { name: 'Delete project?' }))
        .toBeInTheDocument()
    })

    it('should close when the user activates the cancel action', async () => {
      const screen = await render(
        <AlertDialog defaultOpen>
          <AlertDialogContent>
            <AlertDialogTitle>Delete project?</AlertDialogTitle>
            <AlertDialogFooter>
              <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>,
      )

      await screen.getByRole('button', { name: 'Cancel' }).click()

      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    })

    it('should close with Escape and restore focus to the trigger', async () => {
      const screen = await render(
        <AlertDialog>
          <AlertDialogTrigger>Delete project</AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogTitle>Delete project?</AlertDialogTitle>
            <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
          </AlertDialogContent>
        </AlertDialog>,
      )

      const trigger = screen.getByRole('button', { name: 'Delete project' })
      await trigger.click()
      await userEvent.keyboard('{Escape}')

      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('should restore focus to the trigger when dismissed via cancel', async () => {
      const screen = await render(
        <AlertDialog>
          <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
            Delete project
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete project?</AlertDialogTitle>
              <AlertDialogDescription>This action cannot be undone.</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton variant="secondary">Cancel</AlertDialogCancelButton>
              <AlertDialogConfirmButton>Delete</AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>,
      )

      const trigger = screen.getByRole('button', { name: 'Delete project' })
      await trigger.click()
      const dialog = screen.getByRole('alertdialog', { name: 'Delete project?' })
      await expect.element(dialog).toBeVisible()

      await userEvent.click(document.body)
      await expect.element(dialog).toHaveAttribute('data-open')

      await screen.getByRole('button', { name: 'Cancel' }).click()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('should invoke AlertDialogConfirmButton onClick without auto-closing until closed via actionsRef', async () => {
      const onConfirm = vi.fn()
      let shouldClose = false

      function ConfirmActionDialog() {
        const actionsRef = React.useRef<AlertDialogActions>(null)

        return (
          <AlertDialog defaultOpen actionsRef={actionsRef}>
            <AlertDialogContent>
              <AlertDialogTitle>Delete project?</AlertDialogTitle>
              <AlertDialogFooter>
                <AlertDialogConfirmButton
                  onClick={() => {
                    onConfirm()
                    if (shouldClose) actionsRef.current?.close()
                  }}
                >
                  Delete
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        )
      }

      const screen = await render(<ConfirmActionDialog />)
      const confirmButton = screen.getByRole('button', { name: 'Delete' })

      await confirmButton.click()
      expect(onConfirm).toHaveBeenCalledTimes(1)
      await expect
        .element(screen.getByRole('alertdialog', { name: 'Delete project?' }))
        .toBeVisible()

      shouldClose = true
      await confirmButton.click()
      expect(onConfirm).toHaveBeenCalledTimes(2)
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    })

    it('should open with detached trigger payload, close through the handle, and restore focus', async () => {
      function DetachedAlertDialog() {
        const [handle] = React.useState(() => createAlertDialogHandle<{ name: string }>())

        return (
          <React.Fragment>
            <AlertDialogTrigger handle={handle} payload={{ name: 'Staging' }}>
              Delete Staging
            </AlertDialogTrigger>
            <AlertDialog handle={handle}>
              {({ payload }) => (
                <AlertDialogContent>
                  <AlertDialogTitle>Delete {payload?.name}?</AlertDialogTitle>
                  <AlertDialogFooter>
                    <AlertDialogConfirmButton onClick={() => handle.close()}>
                      Confirm
                    </AlertDialogConfirmButton>
                  </AlertDialogFooter>
                </AlertDialogContent>
              )}
            </AlertDialog>
          </React.Fragment>
        )
      }

      const screen = await render(<DetachedAlertDialog />)
      const trigger = screen.getByRole('button', { name: 'Delete Staging' })

      await trigger.click()
      await expect
        .element(screen.getByRole('alertdialog', { name: 'Delete Staging?' }))
        .toBeVisible()

      await screen.getByRole('button', { name: 'Confirm' }).click()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })
  })

  describe('accessibility', () => {
    it('should have no violations in light and dark themes when open', async () => {
      await expectA11yThemes({
        render: () => (
          <AlertDialog defaultOpen>
            <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
              Delete project
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete project?</AlertDialogTitle>
                <AlertDialogDescription>
                  This action cannot be undone. All workflows, datasets, and API keys will be
                  permanently removed.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogBody>
                <Field name="confirm">
                  <FieldLabel>Project name</FieldLabel>
                  <Input placeholder="Enter project name" />
                </Field>
              </AlertDialogBody>
              <AlertDialogFooter>
                <AlertDialogCancelButton variant="secondary">Cancel</AlertDialogCancelButton>
                <AlertDialogConfirmButton>Delete</AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        ),
        play: async ({ screen }) => {
          await expect
            .element(screen.getByRole('alertdialog', { name: 'Delete project?' }))
            .toBeVisible()
        },
        rules: [
          {
            // Known dark-mode design-token contrast gaps:
            // - `Button variant="secondary" tone="destructive"` trigger uses `components-button-destructive-secondary-text` on `-bg` (3.88:1 dark).
            // - `AlertDialogConfirmButton` (`Button variant="primary" tone="destructive"`) uses `components-button-destructive-primary-text` on `#d92d20` (4.49:1 dark).
            id: 'color-contrast',
            selector:
              '*:not(html[data-theme="dark"] button[aria-haspopup="dialog"]):not(html[data-theme="dark"] button.bg-components-button-destructive-primary-bg)',
          },
        ],
      })
    })

    it('should have no violations for a non-destructive confirmation dialog', async () => {
      await expectA11yThemes({
        render: () => (
          <AlertDialog defaultOpen>
            <AlertDialogTrigger render={<Button variant="primary" />}>
              Publish changes
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Publish the latest draft?</AlertDialogTitle>
                <AlertDialogDescription>
                  Collaborators will immediately see the new workflow.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton variant="secondary">Not now</AlertDialogCancelButton>
                <AlertDialogConfirmButton tone="default">Publish</AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        ),
        play: async ({ screen }) => {
          await expect
            .element(screen.getByRole('alertdialog', { name: 'Publish the latest draft?' }))
            .toBeVisible()
        },
      })
    })
  })
})
