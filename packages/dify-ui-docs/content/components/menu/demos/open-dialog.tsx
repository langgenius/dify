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

type App = {
  id: string
  name: string
  mode: string
}

const apps: App[] = [
  { id: 'support-bot', name: 'Customer support bot', mode: 'Chatflow' },
  { id: 'release-notes', name: 'Release notes writer', mode: 'Workflow' },
  { id: 'contract-review', name: 'Contract reviewer', mode: 'Workflow' },
]

export function MenuOpenDialogDemo() {
  const [confirmDialog] = React.useState(() => createAlertDialogHandle<App>())

  return (
    <React.Fragment>
      <ul className="flex w-full max-w-sm flex-col divide-y divide-divider-subtle">
        {apps.map((app) => (
          <li key={app.id} className="flex items-center gap-3 py-2.5">
            <div className="min-w-0 flex-1">
              <p className="truncate system-sm-medium text-text-primary">{app.name}</p>
              <p className="truncate system-xs-regular text-text-tertiary">{app.mode}</p>
            </div>
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    aria-label={`More actions for ${app.name}`}
                    className="shrink-0 active:bg-state-base-active data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                  >
                    <span aria-hidden="true" className="i-ri-more-fill size-4" />
                  </IconButton>
                }
              />
              <MenuContent align="end" className="w-40">
                <MenuItem>Duplicate</MenuItem>
                <MenuItem>Export DSL</MenuItem>
                <MenuSeparator />
                <MenuItem variant="destructive" onClick={() => confirmDialog.openWithPayload(app)}>
                  Clear logs
                </MenuItem>
              </MenuContent>
            </Menu>
          </li>
        ))}
      </ul>
      <AlertDialog<App> handle={confirmDialog}>
        {({ payload }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Clear logs for {payload?.name}?</AlertDialogTitle>
              <AlertDialogDescription>
                All run logs for this app are permanently removed. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
              <AlertDialogConfirmButton onClick={() => confirmDialog.close()}>
                Clear logs
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </React.Fragment>
  )
}
