import { Dialog, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { QueryClientProvider } from '@tanstack/react-query'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryClient, seedSystemFeatures } from '@/test/console/query-data'
import { EditorResourceScope } from '../../../../editor-resource/provider'
import ActionMenu from '../index'

function Harness({ mountOnOpen }: { mountOnOpen: boolean }) {
  const [open, setOpen] = useState(false)
  const [dialogOpen, setDialogOpen] = useState(false)
  return (
    <>
      <ActionMenu
        workflowId="version-1"
        isNamedVersion
        isShowDelete
        canImportExportDSL
        open={open}
        setOpen={setOpen}
        handleClickActionMenuItem={() => setDialogOpen(true)}
      />
      {(!mountOnOpen || dialogOpen) && (
        <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
          <DialogContent>
            <DialogTitle>Confirm delete</DialogTitle>
            <DialogClose>Cancel</DialogClose>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

type Locator = ReturnType<typeof page.getByRole>

const pointer = {
  select: async (trigger: HTMLElement | SVGElement, item: Locator) => {
    await userEvent.click(trigger)
    await item.click()
  },
  dismiss: (cancel: Locator) => cancel.click(),
}

const keyboard = {
  select: async (trigger: HTMLElement | SVGElement, item: Locator) => {
    trigger.focus()
    await userEvent.keyboard('{Enter}')
    await expect.element(item).toBeVisible()
    await userEvent.keyboard('{End}')
    await expect.element(item).toHaveFocus()
    await userEvent.keyboard('{Enter}')
  },
  dismiss: () => userEvent.keyboard('{Escape}'),
}

it.each([
  { name: 'pointer, mounted dialog', input: pointer, mountOnOpen: false },
  { name: 'keyboard, mounted dialog', input: keyboard, mountOnOpen: false },
  { name: 'pointer, dialog mounted on open', input: pointer, mountOnOpen: true },
  { name: 'keyboard, dialog mounted on open', input: keyboard, mountOnOpen: true },
])(
  'returns focus to the menu trigger when a dialog opened from an item closes ($name)',
  async ({ input, mountOnOpen }) => {
    const queryClient = createConsoleQueryClient()
    seedSystemFeatures(queryClient, { deployment_edition: 'COMMUNITY' })
    const store = createStore()
    store.set(queryClientAtom, queryClient)
    await render(
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <EditorResourceScope
            resource={{
              kind: 'app',
              collaborationEnabled: false,
              appId: 'app-1',
              mode: 'workflow',
            }}
          >
            <Harness mountOnOpen={mountOnOpen} />
          </EditorResourceScope>
        </QueryClientProvider>
      </Provider>,
    )
    // The modal dialog hides the trigger from role queries, so keep its element.
    const trigger = page.getByRole('button', { name: 'common.operation.more' }).element()
    await input.select(trigger, page.getByRole('menuitem', { name: 'common.operation.delete' }))
    const cancel = page.getByRole('button', { name: 'Cancel' })
    await expect.element(cancel).toHaveFocus()
    expect(trigger).not.toHaveFocus()
    await input.dismiss(cancel)
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    await expect.poll(() => document.activeElement).toBe(trigger)
  },
)
