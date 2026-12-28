import { Button } from '@langgenius/dify-ui/button'
import {
  createDialogHandle,
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

const dslSnippet = `app:
  name: Customer support bot
  mode: advanced-chat
workflow:
  features:
    retriever_resource:
      enabled: true`

export function DialogDetachedTriggerDemo() {
  const [dslDialog] = React.useState(() => createDialogHandle())

  return (
    <React.Fragment>
      <Menu>
        <MenuTrigger
          render={
            <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
          }
        >
          App actions
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
        </MenuTrigger>
        <MenuContent align="start" className="w-44">
          <MenuItem>
            <span
              aria-hidden="true"
              className="i-ri-edit-line size-4 shrink-0 text-text-tertiary"
            />
            Edit info
          </MenuItem>
          <MenuItem>
            <span
              aria-hidden="true"
              className="i-ri-file-copy-line size-4 shrink-0 text-text-tertiary"
            />
            Duplicate
          </MenuItem>
          <MenuSeparator />
          <MenuItem onClick={() => dslDialog.open(null)}>
            <span
              aria-hidden="true"
              className="i-ri-code-s-slash-line size-4 shrink-0 text-text-tertiary"
            />
            View DSL…
          </MenuItem>
        </MenuContent>
      </Menu>
      <Dialog handle={dslDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>App DSL</DialogTitle>
            <DialogDescription>Read-only YAML export for Customer support bot.</DialogDescription>
            <DialogHeaderCloseButton aria-label="Close dialog" />
          </DialogHeader>
          <DialogBody>
            <pre className="overflow-x-auto rounded-lg bg-background-section p-3 font-mono system-xs-regular text-text-secondary">
              {dslSnippet}
            </pre>
          </DialogBody>
          <DialogFooter>
            <DialogClose render={<Button />}>Close</DialogClose>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </React.Fragment>
  )
}
