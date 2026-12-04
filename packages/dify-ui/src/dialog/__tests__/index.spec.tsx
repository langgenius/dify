import type { DialogActions } from '../index'
import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '../../alert-dialog'
import { Button } from '../../button'
import { Field, FieldError, FieldLabel } from '../../field'
import { Form } from '../../form'
import { IconButton } from '../../icon-button'
import { Input } from '../../input'
import { expectA11yThemes } from '../../internal/a11y-test'
import { Textarea } from '../../textarea'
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

    it('should apply backdrop props to a nested dialog backdrop', async () => {
      const screen = await render(
        <Dialog open>
          <DialogContent>
            <DialogTitle>Parent dialog</DialogTitle>
            <Dialog open>
              <DialogContent
                backdropProps={{
                  className: 'bg-transparent',
                  forceRender: true,
                  id: 'nested-dialog-backdrop',
                }}
              >
                <DialogTitle>Nested dialog</DialogTitle>
              </DialogContent>
            </Dialog>
          </DialogContent>
        </Dialog>,
      )

      const backdrop = document.querySelector('#nested-dialog-backdrop')
      expect(backdrop).toBeInstanceOf(HTMLElement)
      expect(getComputedStyle(backdrop as HTMLElement).backgroundColor).toBe('rgba(0, 0, 0, 0)')
      await expect
        .element(screen.getByRole('dialog', { name: 'Nested dialog' }))
        .not.toHaveAttribute('id', 'nested-dialog-backdrop')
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

    it('should handle form submission, pointer dismissal guard, pending veto, field errors, and state reset on reopen', async () => {
      type ApiExtensionFormValues = { name: string; endpoint: string }
      const NAME_TAKEN_ERRORS = { name: 'An extension with this name already exists.' }
      let resolveNextSave: (() => void) | undefined
      let rejectNextSave: ((code: string) => void) | undefined

      function FormDialogDemo() {
        const actionsRef = React.useRef<DialogActions>(null)
        const nameInputRef = React.useRef<HTMLInputElement>(null)
        const [isPending, startTransition] = React.useTransition()

        return (
          <Dialog
            actionsRef={actionsRef}
            disablePointerDismissal
            onOpenChange={(open, details) => {
              if (!open && isPending && details.reason !== 'imperative-action') details.cancel()
            }}
          >
            <DialogTrigger render={<Button />}>Add API extension</DialogTrigger>
            <DialogContent initialFocus={nameInputRef}>
              <DialogHeader>
                <DialogTitle>Add API extension</DialogTitle>
                <DialogDescription>
                  Save the endpoint this workspace calls for external data tools.
                </DialogDescription>
                <DialogHeaderCloseButton aria-label="Close dialog" />
              </DialogHeader>
              <ApiExtensionForm
                nameInputRef={nameInputRef}
                isPending={isPending}
                startTransition={startTransition}
                onSaved={() => actionsRef.current?.close()}
              />
            </DialogContent>
          </Dialog>
        )
      }

      function ApiExtensionForm({
        nameInputRef,
        isPending,
        startTransition,
        onSaved,
      }: {
        nameInputRef: React.RefObject<HTMLInputElement | null>
        isPending: boolean
        startTransition: React.TransitionStartFunction
        onSaved: () => void
      }) {
        const [errorCode, setErrorCode] = React.useState<string | null>(null)
        const fieldErrors = errorCode === 'name_taken' ? NAME_TAKEN_ERRORS : undefined

        const handleSubmit = (_values: ApiExtensionFormValues) => {
          setErrorCode(null)
          startTransition(async () => {
            try {
              await new Promise<void>((resolve, reject) => {
                resolveNextSave = resolve
                rejectNextSave = (code) => reject(new Error(code))
              })
              onSaved()
            } catch (error) {
              setErrorCode(error instanceof Error ? error.message : 'unknown')
            }
          })
        }

        return (
          <Form<ApiExtensionFormValues>
            className="contents"
            errors={fieldErrors}
            onFormSubmit={handleSubmit}
          >
            <DialogBody className="flex flex-col gap-4">
              <Field
                name="name"
                validate={(value) =>
                  typeof value === 'string' && value.trim() ? null : 'Name is required.'
                }
              >
                <FieldLabel>Name</FieldLabel>
                <Input
                  ref={nameInputRef}
                  aria-required
                  readOnly={isPending}
                  autoComplete="off"
                  placeholder="Production API"
                />
                <FieldError />
              </Field>
              <Field name="endpoint">
                <FieldLabel>Endpoint</FieldLabel>
                <Input
                  type="url"
                  required
                  readOnly={isPending}
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="https://api.example.com"
                />
                <FieldError match="valueMissing">Endpoint is required.</FieldError>
                <FieldError match="typeMismatch">Enter a valid URL.</FieldError>
              </Field>
            </DialogBody>
            <DialogFooter>
              <DialogClose render={<Button />}>Cancel</DialogClose>
              <Button type="submit" variant="primary" loading={isPending}>
                Save
              </Button>
            </DialogFooter>
          </Form>
        )
      }

      const screen = await render(<FormDialogDemo />)
      const trigger = screen.getByRole('button', { name: 'Add API extension' })

      await trigger.click()
      const dialog = screen.getByRole('dialog', { name: 'Add API extension' })
      const nameInput = screen.getByRole('textbox', { name: 'Name' })
      await expect.element(nameInput).toHaveFocus()

      await userEvent.type(nameInput, 'Production API')
      await userEvent.click(document.body)
      await expect.element(dialog).toHaveAttribute('data-open')
      await expect.element(nameInput).toHaveValue('Production API')

      await userEvent.type(
        screen.getByRole('textbox', { name: 'Endpoint' }),
        'https://api.example.com',
      )
      await userEvent.keyboard('{Enter}')
      const saveButton = screen.getByRole('button', { name: 'Save' })
      await expect.element(saveButton).toHaveAttribute('aria-disabled', 'true')

      await userEvent.keyboard('{Escape}')
      await expect.element(dialog).toHaveAttribute('data-open')

      rejectNextSave?.('name_taken')
      await expect
        .element(screen.getByText('An extension with this name already exists.'))
        .toBeVisible()
      await expect.element(nameInput).toHaveAttribute('aria-invalid', 'true')
      await expect.element(nameInput).toHaveFocus()

      await userEvent.fill(nameInput, 'Staging API')
      await expect
        .element(screen.getByText('An extension with this name already exists.'))
        .not.toBeInTheDocument()

      await userEvent.keyboard('{Enter}')
      await expect.element(saveButton).toHaveAttribute('aria-disabled', 'true')
      resolveNextSave?.()
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()

      await trigger.click()
      await expect
        .element(screen.getByRole('dialog', { name: 'Add API extension' }))
        .toBeInTheDocument()
      await expect.element(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('')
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

    it('should render a docked side panel with transparent backdrop and restore focus on Escape', async () => {
      const screen = await render(
        <Dialog>
          <DialogTrigger render={<Button />}>View run detail</DialogTrigger>
          <DialogPortal>
            <DialogBackdrop className="bg-transparent" />
            <DialogPopup className="fixed inset-e-2 top-16 bottom-4 flex w-120 max-w-[calc(100vw-1rem)] flex-col overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl">
              <DialogHeader>
                <DialogTitle>Run detail</DialogTitle>
                <DialogDescription>Node executions for the selected message.</DialogDescription>
                <DialogHeaderCloseButton aria-label="Close panel" />
              </DialogHeader>
              <DialogBody>
                <p>LLM: 1.84s</p>
              </DialogBody>
            </DialogPopup>
          </DialogPortal>
        </Dialog>,
      )

      const trigger = screen.getByRole('button', { name: 'View run detail' })
      const triggerElement = trigger.element()
      await trigger.click()
      await expect.element(screen.getByRole('dialog', { name: 'Run detail' })).toBeVisible()
      await expect.element(triggerElement).toBeVisible()

      await userEvent.keyboard('{Escape}')
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(trigger).toHaveFocus()
    })

    it('should pass payload from detached triggers and restore focus when closed through the handle', async () => {
      type ApiKeyPayload = { name: string; lastUsed: string }
      const apiKeys: readonly ApiKeyPayload[] = [
        { name: 'Production', lastUsed: '2 minutes ago' },
        { name: 'Staging', lastUsed: '3 days ago' },
      ]

      function DetachedTriggersDemo() {
        const [dialogHandle] = React.useState(() => createDialogHandle<ApiKeyPayload>())

        return (
          <React.Fragment>
            <ul>
              {apiKeys.map((apiKey) => (
                <li key={apiKey.name}>
                  <DialogTrigger
                    handle={dialogHandle}
                    payload={apiKey}
                    render={<Button size="small" variant="secondary" />}
                  >
                    Edit {apiKey.name}
                  </DialogTrigger>
                </li>
              ))}
            </ul>
            <Dialog handle={dialogHandle}>
              {({ payload }) => (
                <DialogContent>
                  <DialogHeader>
                    <DialogTitle>Edit {payload?.name} key</DialogTitle>
                    <DialogDescription>Last used {payload?.lastUsed}.</DialogDescription>
                    <DialogHeaderCloseButton aria-label="Close dialog" />
                  </DialogHeader>
                  <DialogBody>
                    <Field name="name">
                      <FieldLabel>Key name</FieldLabel>
                      <Input defaultValue={payload?.name} />
                    </Field>
                  </DialogBody>
                  <DialogFooter>
                    <DialogClose render={<Button />}>Cancel</DialogClose>
                    <Button variant="primary" onClick={() => dialogHandle.close()}>
                      Save
                    </Button>
                  </DialogFooter>
                </DialogContent>
              )}
            </Dialog>
          </React.Fragment>
        )
      }

      const screen = await render(<DetachedTriggersDemo />)

      const stagingTrigger = screen.getByRole('button', { name: 'Edit Staging' })
      await stagingTrigger.click()
      await expect.element(screen.getByRole('dialog', { name: 'Edit Staging key' })).toBeVisible()
      await expect.element(screen.getByRole('textbox', { name: 'Key name' })).toHaveValue('Staging')

      await screen.getByRole('button', { name: 'Save' }).click()
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(stagingTrigger).toHaveFocus()
    })

    it('should veto closing a dirty dialog and coordinate with a nested AlertDialog', async () => {
      function UnsavedChangesDemo() {
        const [open, setOpen] = React.useState(false)
        const [confirmOpen, setConfirmOpen] = React.useState(false)
        const [saved, setSaved] = React.useState('')
        const [draft, setDraft] = React.useState('')

        return (
          <Dialog
            open={open}
            onOpenChange={(nextOpen, details) => {
              if (!nextOpen && draft !== saved) {
                details.cancel()
                setConfirmOpen(true)
                return
              }
              setOpen(nextOpen)
            }}
          >
            <DialogTrigger render={<Button />}>Edit description</DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Edit description</DialogTitle>
                <DialogDescription>Shown on the app card.</DialogDescription>
                <DialogHeaderCloseButton aria-label="Close dialog" />
              </DialogHeader>
              <DialogBody>
                <Field name="description">
                  <FieldLabel>Description</FieldLabel>
                  <Textarea value={draft} onValueChange={setDraft} />
                </Field>
              </DialogBody>
              <DialogFooter>
                <DialogClose render={<Button />}>Cancel</DialogClose>
                <Button
                  variant="primary"
                  onClick={() => {
                    setSaved(draft)
                    setOpen(false)
                  }}
                >
                  Save
                </Button>
              </DialogFooter>
              <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
                    <AlertDialogDescription>
                      Your edits to the description will be lost.
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancelButton variant="secondary">
                      Keep editing
                    </AlertDialogCancelButton>
                    <AlertDialogConfirmButton
                      onClick={() => {
                        setConfirmOpen(false)
                        setDraft(saved)
                        setOpen(false)
                      }}
                    >
                      Discard
                    </AlertDialogConfirmButton>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            </DialogContent>
          </Dialog>
        )
      }

      const screen = await render(<UnsavedChangesDemo />)

      await screen.getByRole('button', { name: 'Edit description' }).click()
      const dialog = screen.getByRole('dialog', { name: 'Edit description' })
      const dialogElement = dialog.element()
      const description = screen.getByRole('textbox', { name: 'Description' })
      await userEvent.type(description, 'Answers support tickets')

      await userEvent.keyboard('{Escape}')
      const alert = screen.getByRole('alertdialog', { name: 'Discard unsaved changes?' })
      await expect.element(alert).toBeVisible()
      await expect.element(dialogElement).toHaveAttribute('data-nested-dialog-open')

      await screen.getByRole('button', { name: 'Keep editing' }).click()
      await expect.element(screen.getByRole('alertdialog')).not.toBeInTheDocument()
      await expect.element(description).toHaveValue('Answers support tickets')

      await userEvent.keyboard('{Escape}')
      await screen.getByRole('button', { name: 'Discard' }).click()
      await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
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
