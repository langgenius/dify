import type {
  PopoverActions,
  PopoverChangeEventDetails,
  PopoverContentProps,
  PopoverProps,
} from '@langgenius/dify-ui/popover'
import type { ComponentProps, ReactElement } from 'react'
import type { EditedApiKey } from '../authorize/api-key-dialog'
import type { Credential, PluginPayload } from '../types'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import Authorize from '../authorize'
import { ApiKeyDialogContent } from '../authorize/api-key-dialog'
import { DeleteCredentialDialogContent } from '../delete-credential-dialog-content'
import { useDeletePluginCredentialHook } from '../hooks/use-credential'
import { useIsSavingApiKey } from '../hooks/use-credential-saving'
import { usePluginAuthAction } from '../hooks/use-plugin-auth-action'
import { CredentialTypeEnum } from '../types'
import Item from './item'

type AuthorizedProps = Pick<PopoverContentProps, 'side' | 'align' | 'sideOffset'> &
  Pick<PopoverProps, 'onOpenChange'> & {
    pluginPayload: PluginPayload
    credentials: Credential[]
    canOAuth?: boolean
    canApiKey?: boolean
    renderTrigger?: (open: boolean, props: ComponentProps<'button'>) => ReactElement
    isOpen?: boolean
    triggerPopupSameWidth?: boolean
    popupClassName?: string
    disableSetDefault?: boolean
    onItemClick?: (id: string) => void
    extraAuthorizationItems?: Credential[]
    showItemSelectedIcon?: boolean
    selectedCredentialId?: string
    onUpdate?: () => void
    notAllowCustomCredential?: boolean
  }
/** Without a credential, the dialog creates one. */
type ApiKeyDialogPayload = { credential?: EditedApiKey }

const Authorized = ({
  pluginPayload,
  credentials,
  canOAuth,
  canApiKey,
  renderTrigger,
  isOpen,
  onOpenChange,
  sideOffset,
  side,
  align = 'start',
  triggerPopupSameWidth = true,
  popupClassName,
  disableSetDefault,
  onItemClick,
  extraAuthorizationItems,
  showItemSelectedIcon,
  selectedCredentialId,
  onUpdate,
  notAllowCustomCredential,
}: AuthorizedProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments', 'plugin'])
  const { canCreateCredential, canManageCredential } = useCredentialPermissions()
  const [isLocalOpen, setIsLocalOpen] = useState(false)
  const popoverActionsRef = useRef<PopoverActions>(null)
  const mergedIsOpen = isOpen ?? isLocalOpen
  const handlePopoverOpenChange = useCallback(
    (open: boolean, details: PopoverChangeEventDetails) => {
      onOpenChange?.(open, details)
      setIsLocalOpen(open)
    },
    [onOpenChange],
  )
  const oAuthCredentials = credentials.filter(
    (credential) => credential.credential_type === CredentialTypeEnum.OAUTH2,
  )
  const apiKeyCredentials = credentials.filter(
    (credential) => credential.credential_type === CredentialTypeEnum.API_KEY,
  )
  const { doingAction, handleSetDefault, handleRename } = usePluginAuthAction(
    pluginPayload,
    onUpdate,
  )
  const [deleteDialog] = useState(() => createAlertDialogHandle<string>())
  const { mutateAsync: deleteCredential, isPending: isDeleting } =
    useDeletePluginCredentialHook(pluginPayload)
  const handleDelete = async (credentialId: string) => {
    if (isDeleting || doingAction || !canManageCredential) return
    try {
      await deleteCredential({ credential_id: credentialId })
    } catch {
      return
    }
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    onUpdate?.()
    deleteDialog.close()
  }
  const openDeleteDialog = (credentialId: string) => {
    if (!canManageCredential) return

    popoverActionsRef.current?.close()
    deleteDialog.openWithPayload(credentialId)
  }
  const [apiKeyDialog] = useState(() => createDialogHandle<ApiKeyDialogPayload>())
  const isSavingApiKey = useIsSavingApiKey(pluginPayload)
  const openApiKeyDialog = (payload: ApiKeyDialogPayload) => {
    popoverActionsRef.current?.close()
    apiKeyDialog.openWithPayload(payload)
  }
  const unavailableCredentials = credentials.filter((credential) => credential.not_allowed_to_use)
  const unavailableCredential = credentials.find(
    (credential) => credential.not_allowed_to_use && credential.is_default,
  )

  return (
    <>
      <Popover
        open={mergedIsOpen}
        actionsRef={popoverActionsRef}
        onOpenChange={handlePopoverOpenChange}
      >
        <PopoverTrigger
          className={triggerPopupSameWidth ? 'w-full' : undefined}
          render={(props, state) =>
            renderTrigger ? (
              renderTrigger(state.open, props)
            ) : (
              <Button
                {...props}
                className={cn(
                  props.className,
                  state.open && 'bg-components-button-secondary-bg-hover',
                )}
              >
                <StatusDot status={unavailableCredential ? 'disabled' : 'success'} />
                {credentials.length}
                &nbsp;
                {credentials.length > 1
                  ? t(($) => $['auth.authorizations'], { ns: 'plugin' })
                  : t(($) => $['auth.authorization'], { ns: 'plugin' })}
                {!!unavailableCredentials.length &&
                  ` (${unavailableCredentials.length} ${t(($) => $['auth.unavailable'], { ns: 'plugin' })})`}
                <span className="i-ri-arrow-down-s-line size-4" />
              </Button>
            )
          }
        />
        <PopoverContent
          aria-label={t(($) => $['auth.authorizations'], { ns: 'plugin' })}
          side={side}
          align={align}
          sideOffset={sideOffset}
          className={cn(
            'border-0 bg-transparent p-0 shadow-none backdrop-blur-none',
            triggerPopupSameWidth && 'w-(--anchor-width)',
          )}
        >
          <div
            className={cn(
              'max-h-90 overflow-y-auto rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg',
              popupClassName,
            )}
          >
            <div className="py-1">
              {!!extraAuthorizationItems?.length && (
                <div className="p-1">
                  {extraAuthorizationItems.map((credential) => (
                    <Item
                      key={credential.id}
                      credential={credential}
                      onItemClick={onItemClick}
                      disableRename
                      disableEdit
                      disableDelete
                      disableSetDefault
                      showSelectedIcon={showItemSelectedIcon}
                      selectedCredentialId={selectedCredentialId}
                    />
                  ))}
                </div>
              )}
              {!!oAuthCredentials.length && (
                <div className="p-1">
                  <div
                    className={cn(
                      'px-3 pt-1 pb-0.5 system-xs-medium text-text-tertiary',
                      showItemSelectedIcon && 'ps-7',
                    )}
                  >
                    OAuth
                  </div>
                  {oAuthCredentials.map((credential) => (
                    <Item
                      key={credential.id}
                      credential={credential}
                      disableEdit
                      onDelete={openDeleteDialog}
                      onSetDefault={handleSetDefault}
                      onRename={handleRename}
                      disableSetDefault={disableSetDefault}
                      onItemClick={onItemClick}
                      showSelectedIcon={showItemSelectedIcon}
                      selectedCredentialId={selectedCredentialId}
                    />
                  ))}
                </div>
              )}
              {!!apiKeyCredentials.length && (
                <div className="p-1">
                  <div
                    className={cn(
                      'px-3 pt-1 pb-0.5 system-xs-medium text-text-tertiary',
                      showItemSelectedIcon && 'ps-7',
                    )}
                  >
                    API Keys
                  </div>
                  {apiKeyCredentials.map((credential) => (
                    <Item
                      key={credential.id}
                      credential={credential}
                      onDelete={openDeleteDialog}
                      onEdit={(credential) => openApiKeyDialog({ credential })}
                      onSetDefault={handleSetDefault}
                      disableSetDefault={disableSetDefault}
                      disableRename
                      onItemClick={onItemClick}
                      onRename={handleRename}
                      showSelectedIcon={showItemSelectedIcon}
                      selectedCredentialId={selectedCredentialId}
                    />
                  ))}
                </div>
              )}
            </div>
            {!notAllowCustomCredential && (
              <>
                <div className="h-px bg-divider-subtle"></div>
                <div className="p-2">
                  <Authorize
                    pluginPayload={pluginPayload}
                    theme="secondary"
                    showDivider={false}
                    canOAuth={canOAuth}
                    canApiKey={canApiKey}
                    onUpdate={onUpdate}
                    onApiKeyClick={() => openApiKeyDialog({})}
                  />
                </div>
              </>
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
        {({ payload: credentialId }) => (
          <DeleteCredentialDialogContent
            isDeleting={isDeleting}
            disabled={!canManageCredential || doingAction}
            onConfirm={() => {
              if (credentialId) void handleDelete(credentialId)
            }}
          />
        )}
      </AlertDialog>
      <Dialog
        handle={apiKeyDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSavingApiKey && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload }) => (
          <ApiKeyDialogContent
            pluginPayload={pluginPayload}
            credential={payload?.credential}
            disabled={payload?.credential ? !canManageCredential : !canCreateCredential}
            onClose={() => apiKeyDialog.close()}
            onUpdate={onUpdate}
          />
        )}
      </Dialog>
    </>
  )
}

export default memo(Authorized)
