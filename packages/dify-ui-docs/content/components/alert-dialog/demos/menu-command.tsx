import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

export function AlertDialogMenuCommandDemo() {
  const [deleteDialog] = React.useState(() => createAlertDialogHandle())

  return (
    <React.Fragment>
      <div className="flex w-full max-w-80 items-center gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
          <span aria-hidden="true" className="i-ri-chat-smile-2-line size-4" />
        </span>
        <div className="min-w-0 grow">
          <p className="truncate system-sm-semibold text-text-primary">Customer Support Bot</p>
          <p className="system-2xs-medium-uppercase text-text-tertiary">Chatflow</p>
        </div>
        <Menu>
          <MenuTrigger
            render={
              <IconButton
                aria-label="More actions for Customer Support Bot"
                className="shrink-0 data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
              >
                <span aria-hidden="true" className="i-ri-more-fill size-4" />
              </IconButton>
            }
          />
          <MenuContent align="end" className="w-40">
            <MenuItem>
              <span
                aria-hidden="true"
                className="i-ri-edit-line size-4 shrink-0 text-text-tertiary"
              />
              Rename
            </MenuItem>
            <MenuItem>
              <span
                aria-hidden="true"
                className="i-ri-file-copy-line size-4 shrink-0 text-text-tertiary"
              />
              Duplicate
            </MenuItem>
            <MenuSeparator />
            <MenuItem variant="destructive" onClick={() => deleteDialog.open(null)}>
              <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
              Delete
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
      <AlertDialog handle={deleteDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Customer Support Bot?</AlertDialogTitle>
            <AlertDialogDescription>
              The app, its logs and its API access are removed. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
            <AlertDialogConfirmButton onClick={() => deleteDialog.close()}>
              Delete
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </React.Fragment>
  )
}
