import type { PopoverActions, PopoverContentProps, PopoverProps } from '@langgenius/dify-ui/popover'
import type { ComponentProps, MouseEvent, ReactElement } from 'react'
import type {
  ConfigurationMethodEnum,
  Credential,
  CustomConfigurationModelFixedFields,
  CustomModel,
  ModelModalModeEnum,
  ModelProvider,
} from '../../declarations'
import type { CredentialSaved } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { noop, useMutation } from '@tanstack/react-query'
import { Fragment, memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useRefreshModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { modelCredentialDialog, preloadModelCredentialDialog } from '../../model-modal/handle'
import AuthorizedItem from './authorized-item'

type AuthorizedProps = Pick<PopoverContentProps, 'side' | 'align'> &
  Pick<PopoverProps, 'onOpenChange'> & {
    provider: ModelProvider
    configurationMethod: ConfigurationMethodEnum
    currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
    authParams?: {
      isModelCredential?: boolean
      onUpdate?: CredentialSaved
      onRemove?: (credentialId: string) => void
      mode?: ModelModalModeEnum
    }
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
const Authorized = ({
  provider,
  configurationMethod,
  currentCustomConfigurationModelFixedFields,
  items,
  authParams,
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
  const { isModelCredential, onUpdate, onRemove, mode } = authParams || {}
  const { handleRefreshModel } = useRefreshModel()
  const [deleteTarget, setDeleteTarget] = useState<{
    credential: Credential
    model?: CustomModel
  } | null>(null)
  const modelProvider = consoleQuery.workspaces.current.modelProviders.byProvider
  const { mutateAsync: deleteProviderCredential, isPending: isDeletingProviderCredential } =
    useMutation(modelProvider.credentials.delete.mutationOptions({ networkMode: 'always' }))
  const { mutateAsync: deleteModelCredential, isPending: isDeletingModelCredential } = useMutation(
    modelProvider.models.credentials.delete.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: activeProviderCredential, isPending: isActivatingProviderCredential } =
    useMutation(modelProvider.credentials.switch.post.mutationOptions({ networkMode: 'always' }))
  const { mutateAsync: activeModelCredential, isPending: isActivatingModelCredential } =
    useMutation(
      modelProvider.models.credentials.switch.post.mutationOptions({ networkMode: 'always' }),
    )
  const isDeleting = isDeletingProviderCredential || isDeletingModelCredential
  const isActivating = isActivatingProviderCredential || isActivatingModelCredential
  const doingAction = isDeleting || isActivating

  const resolveModelContext = useCallback(
    (model?: CustomModel): CustomModel | undefined =>
      model ??
      (currentCustomConfigurationModelFixedFields
        ? {
            model: currentCustomConfigurationModelFixedFields.__model_name,
            model_type: currentCustomConfigurationModelFixedFields.__model_type,
          }
        : undefined),
    [currentCustomConfigurationModelFixedFields],
  )

  const handleOpenModal = useCallback(
    (credential?: Credential, model?: CustomModel) => {
      modelCredentialDialog.openWithPayload({
        provider,
        configurateMethod: configurationMethod,
        currentCustomConfigurationModelFixedFields,
        isModelCredential,
        credential,
        model,
        onSave: onUpdate,
        mode,
      })
    },
    [
      provider,
      configurationMethod,
      currentCustomConfigurationModelFixedFields,
      isModelCredential,
      onUpdate,
      mode,
    ],
  )

  const handleActiveCredential = useCallback(
    async (credential: Credential, model?: CustomModel) => {
      if (doingAction) return

      const modelContext = model ?? (isModelCredential ? resolveModelContext() : undefined)
      if (modelContext) {
        await activeModelCredential({
          params: { provider: provider.provider },
          body: {
            credential_id: credential.credential_id,
            model: modelContext.model,
            model_type: modelContext.model_type,
          },
        })
      } else {
        await activeProviderCredential({
          params: { provider: provider.provider },
          body: { credential_id: credential.credential_id },
        })
      }
      toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
      handleRefreshModel(provider, undefined, true)
    },
    [
      activeModelCredential,
      activeProviderCredential,
      doingAction,
      handleRefreshModel,
      isModelCredential,
      provider,
      resolveModelContext,
      t,
    ],
  )

  const handleConfirmDelete = useCallback(async () => {
    if (doingAction || !deleteTarget) return

    if (isModelCredential) {
      const modelContext = resolveModelContext(deleteTarget.model)
      if (!modelContext) return

      await deleteModelCredential({
        params: { provider: provider.provider },
        query: {
          credential_id: deleteTarget.credential.credential_id,
          model: modelContext.model,
          model_type: modelContext.model_type,
        },
      })
    } else {
      await deleteProviderCredential({
        params: { provider: provider.provider },
        body: { credential_id: deleteTarget.credential.credential_id },
      })
    }
    handleRefreshModel(provider, undefined, true)
    onRemove?.(deleteTarget.credential.credential_id)
    setDeleteTarget(null)
  }, [
    deleteModelCredential,
    deleteProviderCredential,
    deleteTarget,
    doingAction,
    handleRefreshModel,
    isModelCredential,
    onRemove,
    provider,
    resolveModelContext,
  ])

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
      setDeleteTarget({ credential, model })
    },
    [canManageCredential],
  )

  const handleItemClick = useCallback(
    (credential: Credential, model?: CustomModel) => {
      if (!canUseCredential) return

      if (disableItemClick) return

      if (onItemClick) onItemClick(credential, model)
      else void handleActiveCredential(credential, model).catch(noop)

      popoverActionsRef.current?.close()
    },
    [canUseCredential, handleActiveCredential, onItemClick, disableItemClick],
  )
  const notAllowCustomCredential = provider.allow_custom_token === false
  const canPreload = !disabled && (canCreateCredential || canManageCredential)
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
      <Popover
        open={isOpen}
        onOpenChange={(open, eventDetails) => {
          if (open && canPreload) preloadModelCredentialDialog()
          onOpenChange?.(open, eventDetails)
        }}
        actionsRef={popoverActionsRef}
      >
        <PopoverTrigger
          render={(props, state) => renderTrigger(state.open, props)}
          disabled={disabled}
          onClick={handleTriggerClick}
          onPointerEnter={canPreload ? preloadModelCredentialDialog : undefined}
          onFocus={canPreload ? preloadModelCredentialDialog : undefined}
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
                  onClick={() =>
                    handleEdit(
                      undefined,
                      currentCustomConfigurationModelFixedFields
                        ? {
                            model: currentCustomConfigurationModelFixedFields.__model_name,
                            model_type: currentCustomConfigurationModelFixedFields.__model_type,
                          }
                        : undefined,
                    )
                  }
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
        open={!!deleteTarget}
        onOpenChange={(open, eventDetails) => {
          if (open) return
          if (isDeleting) {
            eventDetails.cancel()
            return
          }
          setDeleteTarget(null)
        }}
      >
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
              disabled={doingAction && !isDeleting}
              onClick={() => {
                void handleConfirmDelete().catch(noop)
              }}
            >
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

export default memo(Authorized)
