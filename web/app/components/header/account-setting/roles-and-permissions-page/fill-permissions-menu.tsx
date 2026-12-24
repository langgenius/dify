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
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

/** Replaces the selected permissions with those of an existing role or permission set. */
export function FillPermissionsMenu<Source extends { id: string; name: string }>({
  sources,
  hasSelection,
  onFill,
}: {
  sources: Source[]
  /** Whether filling would discard permissions that are already selected. */
  hasSelection: boolean
  onFill: (source: Source) => void
}) {
  const { t } = useTranslation(['common', 'permission'])
  const [confirmHandle] = useState(() => createAlertDialogHandle<Source>())

  return (
    <>
      <Menu>
        <MenuTrigger render={<Button size="sm" />}>
          {t(($) => $['startFrom.action'], { ns: 'permission' })}
          <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
        </MenuTrigger>
        <MenuContent align="end" className="max-w-80 min-w-(--anchor-width)">
          {sources.map((source) => (
            <MenuItem
              key={source.id}
              onClick={() => {
                if (hasSelection) confirmHandle.openWithPayload(source)
                else onFill(source)
              }}
            >
              <span className="truncate">{source.name}</span>
            </MenuItem>
          ))}
        </MenuContent>
      </Menu>
      <AlertDialog handle={confirmHandle}>
        {({ payload: source }) =>
          source && (
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t(($) => $['startFrom.confirmTitle'], { ns: 'permission' })}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {t(($) => $['startFrom.confirmDescription'], {
                    ns: 'permission',
                    name: source.name,
                  })}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton>
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton
                  tone="default"
                  onClick={() => {
                    onFill(source)
                    confirmHandle.close()
                  }}
                >
                  {t(($) => $['operation.confirm'], { ns: 'common' })}
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          )
        }
      </AlertDialog>
    </>
  )
}
