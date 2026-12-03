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
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

type App = {
  id: string
  name: string
}

const apps: App[] = [
  { id: 'support-bot', name: 'Customer support bot' },
  { id: 'release-notes', name: 'Release notes writer' },
]

export function MenuOpenDialogDemo() {
  const [deleteDialog] = React.useState(() => createAlertDialogHandle<App>())

  return (
    <>
      <ul className="flex w-72 flex-col gap-1">
        {apps.map((app) => (
          <li
            key={app.id}
            className="flex items-center justify-between rounded-lg py-1 ps-3 pe-1 system-sm-medium text-text-secondary hover:bg-state-base-hover"
          >
            {app.name}
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    aria-label={`More actions for ${app.name}`}
                    className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                  >
                    <span aria-hidden className="i-ri-more-fill size-4" />
                  </IconButton>
                }
              />
              <MenuContent align="end" className="w-40">
                <MenuItem>Duplicate</MenuItem>
                <MenuItem variant="destructive" onClick={() => deleteDialog.openWithPayload(app)}>
                  Delete
                </MenuItem>
              </MenuContent>
            </Menu>
          </li>
        ))}
      </ul>
      <AlertDialog<App> handle={deleteDialog}>
        {({ payload }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete {payload?.name}?</AlertDialogTitle>
              <AlertDialogDescription>
                The app, its logs and its API keys are removed. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
              <AlertDialogConfirmButton onClick={() => deleteDialog.close()}>
                Delete
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}
