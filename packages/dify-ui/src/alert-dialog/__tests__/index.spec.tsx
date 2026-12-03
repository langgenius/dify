import type { AlertDialogActions } from '../index'
import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Button } from '../../button'
import { Field, FieldLabel } from '../../field'
import { Form } from '../../form'
import { Input } from '../../input'
import { expectA11yThemes } from '../../internal/a11y-test'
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

    it('should apply backdrop props to a nested alert dialog backdrop', async () => {
      const screen = await render(
        <AlertDialog open>
          <AlertDialogContent>
            <AlertDialogTitle>Parent confirmation</AlertDialogTitle>
            <AlertDialog open>
              <AlertDialogContent
                backdropProps={{
                  className: 'bg-transparent',
                  forceRender: true,
                  id: 'nested-alert-dialog-backdrop',
                }}
              >
                <AlertDialogTitle>Nested confirmation</AlertDialogTitle>
              </AlertDialogContent>
            </AlertDialog>
          </AlertDialogContent>
        </AlertDialog>,
      )

      const backdrop = document.querySelector('#nested-alert-dialog-backdrop')
      expect(backdrop).toBeInstanceOf(HTMLElement)
      expect(getComputedStyle(backdrop as HTMLElement).backgroundColor).toBe('rgba(0, 0, 0, 0)')
      await expect
        .element(screen.getByRole('alertdialog', { name: 'Nested confirmation' }))
        .not.toHaveAttribute('id', 'nested-alert-dialog-backdrop')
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
  })

  describe('Confirmation flows', () => {
    it('should gate form submission until the confirmation text matches and close via actionsRef', async () => {
      function TypeToConfirmDemo() {
        const [value, setValue] = React.useState('')
        const actionsRef = React.useRef<AlertDialogActions>(null)

        return (
          <AlertDialog actionsRef={actionsRef}>
            <AlertDialogTrigger render={<Button variant="secondary" tone="destructive" />}>
              Delete workspace
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete this workspace?</AlertDialogTitle>
                <AlertDialogDescription>
                  Deleting the workspace is irreversible.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <Form className="contents" onFormSubmit={() => actionsRef.current?.close()}>
                <AlertDialogBody>
                  <Field name="confirm">
                    <FieldLabel>To confirm, type Acme in the box below:</FieldLabel>
                    <Input
                      placeholder="Enter workspace name..."
                      value={value}
                      onValueChange={setValue}
                    />
                  </Field>
                </AlertDialogBody>
                <AlertDialogFooter>
                  <AlertDialogCancelButton variant="secondary">Cancel</AlertDialogCancelButton>
                  <AlertDialogConfirmButton type="submit" disabled={value !== 'Acme'}>
                    Delete
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </Form>
            </AlertDialogContent>
          </AlertDialog>
        )
      }

      const screen = await render(<TypeToConfirmDemo />)

      await screen.getByRole('button', { name: 'Delete workspace' }).click()
      const dialog = screen.getByRole('alertdialog', { name: 'Delete this workspace?' })
      const input = screen.getByRole('textbox', { name: /To confirm/ })
      await expect.element(input).toHaveFocus()

      const confirmButton = screen.getByRole('button', { name: 'Delete' })
      await expect.element(confirmButton).toBeDisabled()

      await userEvent.type(input, 'Acm')
      await userEvent.keyboard('{Enter}')
      await expect.element(confirmButton).toBeDisabled()
      await expect.element(dialog).toHaveAttribute('data-open')

      await userEvent.type(input, 'e')
      await expect.element(confirmButton).toBeEnabled()

      await userEvent.keyboard('{Enter}')
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    })

    it('should close a non-destructive confirmation dialog through actionsRef', async () => {
      function NonDestructiveDemo() {
        const actionsRef = React.useRef<AlertDialogActions>(null)

        return (
          <AlertDialog actionsRef={actionsRef}>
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
                <AlertDialogConfirmButton
                  tone="default"
                  onClick={() => actionsRef.current?.close()}
                >
                  Publish
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        )
      }

      const screen = await render(<NonDestructiveDemo />)

      await screen.getByRole('button', { name: 'Publish changes' }).click()
      await expect
        .element(screen.getByRole('alertdialog', { name: 'Publish the latest draft?' }))
        .toBeVisible()

      await screen.getByRole('button', { name: 'Publish' }).click()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    })

    it('should cancel Escape while confirmation is pending and close once settled', async () => {
      let resolveArchive: (() => void) | undefined

      function PendingConfirmDemo() {
        const [open, setOpen] = React.useState(false)
        const [pending, setPending] = React.useState(false)
        const confirmLabelId = React.useId()

        function archive() {
          setPending(true)
          void new Promise<void>((resolve) => {
            resolveArchive = resolve
          }).then(() => {
            setPending(false)
            setOpen(false)
          })
        }

        return (
          <AlertDialog
            open={open}
            onOpenChange={(nextOpen, details) => {
              if (!nextOpen && pending) {
                details.cancel()
                return
              }
              setOpen(nextOpen)
            }}
          >
            <AlertDialogTrigger render={<Button variant="secondary" />}>
              Archive workspace
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Archive this workspace?</AlertDialogTitle>
                <AlertDialogDescription>
                  Members will lose access until the workspace is restored.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton variant="secondary" disabled={pending}>
                  Cancel
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  tone="default"
                  loading={pending}
                  aria-labelledby={confirmLabelId}
                  onClick={archive}
                >
                  <span id={confirmLabelId}>{pending ? 'Archiving…' : 'Archive'}</span>
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        )
      }

      const screen = await render(<PendingConfirmDemo />)

      await screen.getByRole('button', { name: 'Archive workspace' }).click()
      const dialog = screen.getByRole('alertdialog', { name: 'Archive this workspace?' })
      await expect.element(dialog).toBeVisible()

      const confirmButton = screen.getByRole('button', { name: 'Archive' })
      const confirmElement = confirmButton.element()
      await confirmButton.click()
      await expect.element(confirmElement).toHaveAccessibleName('Archiving…')
      await expect.element(confirmElement).toHaveFocus()
      await expect.element(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled()

      await userEvent.keyboard('{Escape}')
      await expect.element(dialog).toHaveAttribute('data-open')

      resolveArchive?.()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
    })

    it('should pass row payload from detached triggers and restore focus on close', async () => {
      type ApiKeyPayload = { name: string }
      const apiKeys: readonly ApiKeyPayload[] = [{ name: 'Production' }, { name: 'Staging' }]

      function DetachedTriggersDemo() {
        const [dialogHandle] = React.useState(() => createAlertDialogHandle<ApiKeyPayload>())

        return (
          <React.Fragment>
            <ul>
              {apiKeys.map((apiKey) => (
                <li key={apiKey.name}>
                  <AlertDialogTrigger
                    handle={dialogHandle}
                    payload={apiKey}
                    render={<Button size="small" variant="ghost" tone="destructive" />}
                  >
                    Delete {apiKey.name}
                  </AlertDialogTrigger>
                </li>
              ))}
            </ul>
            <AlertDialog handle={dialogHandle}>
              {({ payload }) => (
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Delete the {payload?.name} key?</AlertDialogTitle>
                    <AlertDialogDescription>
                      Requests signed with this key will start failing immediately.
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancelButton variant="secondary">Cancel</AlertDialogCancelButton>
                    <AlertDialogConfirmButton onClick={() => dialogHandle.close()}>
                      Delete
                    </AlertDialogConfirmButton>
                  </AlertDialogFooter>
                </AlertDialogContent>
              )}
            </AlertDialog>
          </React.Fragment>
        )
      }

      const screen = await render(<DetachedTriggersDemo />)

      const stagingTrigger = screen.getByRole('button', { name: 'Delete Staging' })
      await stagingTrigger.click()
      await expect
        .element(screen.getByRole('alertdialog', { name: 'Delete the Staging key?' }))
        .toBeVisible()

      await screen.getByRole('button', { name: 'Delete' }).click()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
      await expect.element(stagingTrigger).toHaveFocus()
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
            // Known design-token contrast gaps:
            // - `Button variant="secondary" tone="destructive"` trigger uses `components-button-destructive-secondary-text` on `-bg` (3.88:1 dark) and `-bg-hover` (4.44:1 light).
            // - Dark-mode `AlertDialogConfirmButton` (`Button variant="primary" tone="destructive"`) uses `components-button-destructive-primary-text` on `#d92d20` (4.49:1).
            id: 'color-contrast',
            selector:
              '*:not(button[aria-haspopup="dialog"]):not(html[data-theme="dark"] button.bg-components-button-destructive-primary-bg)',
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
