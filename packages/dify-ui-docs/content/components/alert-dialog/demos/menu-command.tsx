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
      <Menu>
        <MenuTrigger
          render={
            <IconButton
              aria-label="More actions for Customer Support Bot"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden="true" className="i-ri-more-fill size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end">
          <MenuItem>Rename</MenuItem>
          <MenuItem>Duplicate</MenuItem>
          <MenuSeparator />
          <MenuItem variant="destructive" onClick={() => deleteDialog.open(null)}>
            Delete
          </MenuItem>
        </MenuContent>
      </Menu>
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
