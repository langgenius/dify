import type { PopoverActions, PopoverContentProps, PopoverProps } from '@langgenius/dify-ui/popover'
import type { ComponentProps, MouseEvent, ReactElement } from 'react'
import type { Credential, CustomModel, ModelProvider } from '../../declarations'
import type { CredentialSaved } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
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
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation } from '@tanstack/react-query'
import { Fragment, memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../../atoms'
import { modelCredentialDialog, preloadModelCredentialDialog } from '../../model-modal/handle'
import { modelProviderWrite } from '../../write-options'
import AuthorizedItem from './authorized-item'

type AuthorizedProps = Pick<PopoverContentProps, 'side' | 'align'> &
  Pick<PopoverProps, 'onOpenChange'> & {
    provider: ModelProvider
    /** Whether the credentials belong to custom models instead of the provider. */
    isModelCredential?: boolean
    /** The custom model new credentials are for, when the list is about a single one. */
    model?: CustomModel
    onUpdate?: CredentialSaved
    onRemove?: (credentialId: string) => void
    items: {
      title?: string
      model?: CustomModel
      selectedCredential?: Credential
      credentials: Credential[]
    }[]
    disabled?: boolean
    renderTrigger: (open: boolean, props: ComponentProps<'button'>) => ReactElement
    isOpen?: PopoverProps['open']
    popupClassName?: string
    showItemSelectedIcon?: boolean
    onItemClick?: (credential: Credential, model?: CustomModel) => void
    enableAddModelCredential?: boolean
    triggerOnlyOpenModal?: boolean
    hideAddAction?: boolean
    disableItemClick?: boolean
    popupTitle?: string
    showModelTitle?: boolean
    disableDeleteButShowAction?: boolean
    disableDeleteTip?: string
  }
type DeleteTarget = { credential: Credential; model?: CustomModel }

const Authorized = ({
  provider,
  isModelCredential,
  model: listModel,
  onUpdate,
  onRemove,
  items,
  disabled,
  renderTrigger,
  isOpen,
  onOpenChange,
  side,
  align = 'end',
  popupClassName,
  showItemSelectedIcon,
  onItemClick,
  triggerOnlyOpenModal,
  hideAddAction,
  disableItemClick,
  popupTitle,
  showModelTitle,
  disableDeleteButShowAction,
  disableDeleteTip,
}: AuthorizedProps) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const popoverActionsRef = useRef<PopoverActions>(null)
  const revealProviderModels = useRevealProviderModels()
  const [deleteDialog] = useState(() => createAlertDialogHandle<DeleteTarget>())
  const modelProvider = consoleQuery.workspaces.current.modelProviders.byProvider
  const providerCredentialDeletion = useMutation(
    modelProvider.credentials.delete.mutationOptions({
      ...modelProviderWrite,
      onSuccess: (_data, { body }) => {
        onRemove?.(body.credential_id)
      },
    }),
  )
  const modelCredentialDeletion = useMutation(
    modelProvider.models.credentials.delete.mutationOptions({
      ...modelProviderWrite,
      onSuccess: (_data, { query }) => {
        onRemove?.(query.credential_id)
      },
    }),
  )
  const isDeleting = providerCredentialDeletion.isPending || modelCredentialDeletion.isPending

  const handleOpenModal = useCallback(
    (credential?: Credential, model = listModel) => {
      if (!isModelCredential)
        modelCredentialDialog.openWithPayload({
          type: 'provider-credential',
          inModelSettings: true,
          provider,
          credential,
          onSave: onUpdate,
        })
      else if (model)
        modelCredentialDialog.openWithPayload({
          type: 'model-credential',
          provider,
          model,
          credential,
          onSave: onUpdate,
        })
    },
    [provider, listModel, isModelCredential, onUpdate],
  )

  const handleConfirmDelete = ({ credential, model = listModel }: DeleteTarget) => {
    if (isDeleting) return
    const params = { provider: provider.provider }
    const options = {
      onSuccess: () => {
        revealProviderModels(provider)
        deleteDialog.close()
      },
    }

    if (!isModelCredential) {
      providerCredentialDeletion.mutate(
        { params, body: { credential_id: credential.credential_id } },
        options,
      )
      return
    }

    if (!model) return
    modelCredentialDeletion.mutate(
      {
        params,
        query: {
          model: model.model,
          model_type: model.model_type,
          credential_id: credential.credential_id,
        },
      },
      options,
    )
  }

  const handleEdit = useCallback(
    (credential?: Credential, model?: CustomModel) => {
      if (credential ? !canManageCredential : !canCreateCredential) return

      popoverActionsRef.current?.close()
      handleOpenModal(credential, model)
    },
    [canCreateCredential, canManageCredential, handleOpenModal],
  )
  const handleDelete = useCallback(
    (credential?: Credential, model?: CustomModel) => {
      if (!canManageCredential || !credential) return

      popoverActionsRef.current?.close()
      deleteDialog.openWithPayload({ credential, model })
    },
    [canManageCredential, deleteDialog],
  )

  const handleItemClick = useCallback(
    (credential: Credential, model?: CustomModel) => {
      if (!canUseCredential || disableItemClick) return

      onItemClick?.(credential, model)
      popoverActionsRef.current?.close()
    },
    [canUseCredential, onItemClick, disableItemClick],
  )
  const notAllowCustomCredential = provider.allow_custom_token === false
  const handleTriggerClick = useCallback(
    (event: MouseEvent<HTMLElement>) => {
      if (!triggerOnlyOpenModal) return

      event.preventDefault()
      if (!canCreateCredential || notAllowCustomCredential || disabled) return

      handleOpenModal()
    },
    [
      canCreateCredential,
      disabled,
      handleOpenModal,
      notAllowCustomCredential,
      triggerOnlyOpenModal,
    ],
  )

  return (
    <>
      <Popover open={isOpen} onOpenChange={onOpenChange} actionsRef={popoverActionsRef}>
        <PopoverTrigger
          render={(props, state) => renderTrigger(state.open, props)}
          disabled={disabled}
          onClick={handleTriggerClick}
          onPointerEnter={preloadModelCredentialDialog}
          onFocus={preloadModelCredentialDialog}
        />
        <PopoverContent
          side={side}
          align={align}
          className="border-0 bg-transparent p-0 shadow-none backdrop-blur-none"
        >
          <div
            className={cn(
              'w-90 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-[5px]',
              popupClassName,
            )}
          >
            {popupTitle && (
              <div className="px-3 pt-2.5 pb-0.5 system-xs-medium text-text-tertiary">
                {popupTitle}
              </div>
            )}
            <div className="max-h-76 overflow-y-auto">
              {items.map((item) => (
                <Fragment
                  key={
                    item.model?.model ??
                    item.title ??
                    item.credentials.map((credential) => credential.credential_id).join('-')
                  }
                >
                  <AuthorizedItem
                    provider={provider}
                    title={item.title}
                    model={item.model}
                    credentials={item.credentials}
                    disabled={disabled}
                    disableEdit={!canManageCredential}
                    disableDelete={!canManageCredential}
                    onDelete={handleDelete}
                    disableDeleteButShowAction={disableDeleteButShowAction}
                    disableDeleteTip={disableDeleteTip}
                    onEdit={handleEdit}
                    showItemSelectedIcon={showItemSelectedIcon}
                    selectedCredentialId={item.selectedCredential?.credential_id}
                    onItemClick={canUseCredential ? handleItemClick : undefined}
                    showModelTitle={showModelTitle}
                  />
                  {item !== items[items.length - 1] && (
                    <div className="h-px bg-divider-subtle"></div>
                  )}
                </Fragment>
              ))}
            </div>
            <div className="h-px bg-divider-subtle"></div>
            {isModelCredential &&
              !notAllowCustomCredential &&
              !hideAddAction &&
              canCreateCredential && (
                <Button
                  variant="ghost"
                  disabled={disabled}
                  onClick={() => handleEdit()}
                  className="h-10 w-full justify-start px-3 system-xs-medium text-text-accent-light-mode-only"
                >
                  <span aria-hidden="true" className="i-ri-add-line size-4" />
                  {t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
                </Button>
              )}
            {!isModelCredential &&
              !notAllowCustomCredential &&
              !hideAddAction &&
              canCreateCredential && (
                <div className="p-2">
                  <Button disabled={disabled} onClick={() => handleEdit()} className="w-full">
                    {t(($) => $['modelProvider.auth.addApiKey'], { ns: 'modelProvider' })}
                  </Button>
                </div>
              )}
          </div>
        </PopoverContent>
      </Popover>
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
                onClick={() => payload && handleConfirmDelete(payload)}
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

export default memo(Authorized)
