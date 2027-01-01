import type { PopoverActions, PopoverContentProps, PopoverProps } from '@langgenius/dify-ui/popover'
import type { ComponentProps, ReactNode } from 'react'
import type { CustomModel, ModelProvider } from '../../declarations'
import type { CredentialSaved } from '../../model-modal/handle'
import type { CredentialMenuTarget } from './context'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTitle } from '@langgenius/dify-ui/popover'
import { useMutation } from '@tanstack/react-query'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../../atoms'
import { openModelSettingsCredential } from '../../model-modal/handle'
import { modelProviderWrite } from '../../write-options'
import { CredentialMenuContext, useCredentialMenu } from './context'

type CredentialMenuProps = Pick<PopoverProps, 'open' | 'onOpenChange'> & {
  onSave?: CredentialSaved
  onRemove?: (credentialId: string) => void
  /** A `PopoverTrigger` and a `CredentialMenuContent`. */
  children: ReactNode
}

/** A menu of credentials, with the delete confirmation that stays open after the menu closes. */
export function CredentialMenu({
  onSave,
  onRemove,
  open,
  onOpenChange,
  children,
}: CredentialMenuProps) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const menuActionsRef = useRef<PopoverActions>(null)
  const [deleteDialog] = useState(() => createAlertDialogHandle<CredentialMenuTarget>())
  const revealProviderModels = useRevealProviderModels()
  const { credentials, models } = consoleQuery.workspaces.current.modelProviders.byProvider
  const providerCredentialDeletion = useMutation(
    credentials.delete.mutationOptions({
      ...modelProviderWrite,
      onSuccess: (_data, { query }) => {
        onRemove?.(query.credential_id)
      },
    }),
  )
  const modelCredentialDeletion = useMutation(
    models.credentials.delete.mutationOptions({
      ...modelProviderWrite,
      onSuccess: (_data, { query }) => {
        onRemove?.(query.credential_id)
      },
    }),
  )
  const isDeleting = providerCredentialDeletion.isPending || modelCredentialDeletion.isPending

  const menu: ComponentProps<typeof CredentialMenuContext>['value'] = useMemo(() => {
    const close = () => menuActionsRef.current?.close()
    return {
      close,
      openForm: (target) => {
        close()
        openModelSettingsCredential({ ...target, onSave })
      },
      confirmDelete: (target) => {
        close()
        deleteDialog.openWithPayload(target)
      },
    }
  }, [onSave, deleteDialog])

  const handleDelete = ({
    provider,
    model,
    credential: { credential_id },
  }: CredentialMenuTarget) => {
    const params = { provider: provider.provider }
    const options = {
      onSuccess: () => {
        revealProviderModels(provider)
        deleteDialog.close()
      },
    }
    if (model)
      modelCredentialDeletion.mutate(
        { params, query: { model: model.model, model_type: model.model_type, credential_id } },
        options,
      )
    else providerCredentialDeletion.mutate({ params, query: { credential_id } }, options)
  }

  return (
    <>
      <CredentialMenuContext value={menu}>
        <Popover open={open} onOpenChange={onOpenChange} actionsRef={menuActionsRef}>
          {children}
        </Popover>
      </CredentialMenuContext>
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
              </AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={isDeleting}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                loading={isDeleting}
                onClick={() => payload && handleDelete(payload)}
              >
                {t(($) => $['operation.confirm'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}

/** The menu's surface. Name it with a `CredentialMenuTitle` or `aria-label`. */
export function CredentialMenuContent({
  align = 'end',
  children,
  ...props
}: Pick<PopoverContentProps, 'align' | 'aria-label' | 'children' | 'initialFocus' | 'ref'>) {
  return (
    <PopoverContent
      {...props}
      align={align}
      className="w-90 bg-components-panel-bg-blur backdrop-blur-[5px]"
    >
      {children}
    </PopoverContent>
  )
}

export function CredentialMenuTitle({ children }: { children: ReactNode }) {
  return (
    <PopoverTitle className="px-3 pt-2.5 pb-0.5 system-xs-medium text-text-tertiary">
      {children}
    </PopoverTitle>
  )
}

export function CredentialMenuList({ children }: { children: ReactNode }) {
  return (
    <>
      <div className="max-h-76 divide-y divide-divider-subtle overflow-y-auto">{children}</div>
      <div className="h-px bg-divider-subtle" />
    </>
  )
}

/** Adds a credential of `model`, or of the provider without one, if the user may. */
export function CredentialMenuAddButton({
  provider,
  model,
}: {
  provider: ModelProvider
  model?: CustomModel
}) {
  const { t } = useTranslation(['modelProvider'])
  const { openForm } = useCredentialMenu()
  const { canCreateCredential } = useCredentialPermissions()

  if (!canCreateCredential || provider.allow_custom_token === false) return null

  if (model)
    return (
      <Button
        variant="ghost"
        onClick={() => openForm({ provider, model })}
        className="h-10 w-full justify-start px-3 system-xs-medium text-text-accent-light-mode-only"
      >
        <span aria-hidden="true" className="i-ri-add-line size-4" />
        {t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
      </Button>
    )

  return (
    <div className="p-2">
      <Button onClick={() => openForm({ provider })} className="w-full">
        {t(($) => $['modelProvider.auth.addApiKey'], { ns: 'modelProvider' })}
      </Button>
    </div>
  )
}
