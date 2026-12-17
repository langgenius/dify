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
import { Button } from '@langgenius/dify-ui/button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

export function AlertDialogMenuCommandDemo() {
  const [deleteDialog] = React.useState(() => createAlertDialogHandle())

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
          <MenuItem variant="destructive" onClick={() => deleteDialog.open(null)}>
            <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
            Delete…
          </MenuItem>
        </MenuContent>
      </Menu>
      <AlertDialog handle={deleteDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this app?</AlertDialogTitle>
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
