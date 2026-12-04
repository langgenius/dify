import type { Credential } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useSuspenseQuery } from '@tanstack/react-query'
import { memo, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { CredentialTypeEnum } from '../types'

type ItemProps = {
  credential: Credential
  onDelete?: (id: string) => void
  onEdit?: (id: string, values: Record<string, unknown>) => void
  onSetDefault?: (id: string) => void
  onRename?: (payload: { credential_id: string; name: string }) => void
  disableRename?: boolean
  disableEdit?: boolean
  disableDelete?: boolean
  disableSetDefault?: boolean
  onItemClick?: (id: string) => void
  showSelectedIcon?: boolean
  selectedCredentialId?: string
  disabled?: boolean
}
const Item = ({
  credential,
  onDelete,
  onEdit,
  onSetDefault,
  onRename,
  disableRename,
  disableEdit,
  disableDelete,
  disableSetDefault,
  onItemClick,
  showSelectedIcon,
  selectedCredentialId,
  disabled,
}: ItemProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const credentialNameId = useId()
  const [renaming, setRenaming] = useState(false)
  const [renameValue, setRenameValue] = useState(credential.name)
  const { canUseCredential, canManageCredential } = useCredentialPermissions()
  const isOAuth = credential.credential_type === CredentialTypeEnum.OAUTH2
  const isPersonal = credential.visibility === 'only_me'
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  // Borrowed-from-teammate: the backend explicitly flagged this row as another member's
  // only_me credential, returned only because the current node still references it.
  // Fallback heuristic (created_by mismatch on a selected row) is kept for backends
  // that don't yet emit the flag.
  const isSelected = showSelectedIcon && selectedCredentialId === credential.id
  const isConfiguredByOther =
    !!credential.created_by && !!currentUserId && credential.created_by !== currentUserId
  const isBorrowed =
    !!credential.from_other_member || (isSelected && isConfiguredByOther && isPersonal)
  const showSwitchAwayHint = isBorrowed
  const showAction = useMemo(() => {
    return !(disableRename && disableEdit && disableDelete && disableSetDefault)
  }, [disableRename, disableEdit, disableDelete, disableSetDefault])

  const isSelectionDisabled = disabled || credential.not_allowed_to_use || !canUseCredential
  const itemLabelContent = (
    <>
      {showSelectedIcon && (
        <span className="size-4 shrink-0">
          {selectedCredentialId === credential.id && (
            <span className="i-ri-check-line size-4 text-text-accent" />
          )}
        </span>
      )}
      <StatusDot
        className="ms-2 me-1.5 shrink-0"
        status={credential.not_allowed_to_use ? 'disabled' : 'success'}
      />
      <span
        id={credentialNameId}
        className="truncate system-md-regular text-text-secondary"
        title={credential.name}
      >
        {credential.name}
      </span>
      {credential.is_default && (
        <Badge className="shrink-0">{t(($) => $['auth.default'], { ns: 'plugin' })}</Badge>
      )}
    </>
  )

  const CredentialItem = (
    <div
      key={credential.id}
      className={cn(
        'group relative flex h-8 items-center rounded-lg p-1 hover:bg-state-base-hover',
        renaming && 'bg-state-base-hover',
        isSelectionDisabled && 'cursor-not-allowed opacity-50',
      )}
    >
      {renaming && (
        <div className="flex w-full items-center space-x-1">
          <Input
            aria-label={t(($) => $['operation.rename'], { ns: 'common' })}
            className="h-6 grow"
            value={renameValue}
            onValueChange={setRenameValue}
            placeholder={t(($) => $['placeholder.input'], { ns: 'common' })}
            onClick={(e) => e.stopPropagation()}
          />
          <Button
            size="small"
            variant="primary"
            onClick={(e) => {
              e.stopPropagation()
              onRename?.({
                credential_id: credential.id,
                name: renameValue,
              })
              setRenaming(false)
            }}
          >
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
          <Button
            size="small"
            onClick={(e) => {
              e.stopPropagation()
              setRenaming(false)
            }}
          >
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {!renaming &&
        (onItemClick && !isSelectionDisabled ? (
          <button
            type="button"
            aria-pressed={showSelectedIcon ? isSelected : undefined}
            aria-label={`${t(($) => $['auth.authorization'], { ns: 'plugin' })}: ${credential.name}`}
            className="flex w-0 grow items-center space-x-1.5 rounded-md border-0 bg-transparent p-0 text-start after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => {
              onItemClick(credential.id === '__workspace_default__' ? '' : credential.id)
            }}
          >
            {itemLabelContent}
          </button>
        ) : (
          <div className="flex w-0 grow items-center space-x-1.5">{itemLabelContent}</div>
        ))}
      {!renaming && showSwitchAwayHint && (
        <Infotip>
          <InfotipTrigger
            aria-labelledby={credentialNameId}
            iconVariant="information"
            size="lg"
            className="relative z-1 ms-2 text-text-tertiary"
          />
          <InfotipContent aria-labelledby={credentialNameId}>
            {t(($) => $['auth.onlyAtCreationHintTooltip'], { ns: 'plugin' })}
          </InfotipContent>
        </Infotip>
      )}
      {!showSwitchAwayHint && credential.from_enterprise && (
        <Badge className="relative z-1 shrink-0">
          {t(($) => $['auth.enterprise'], { ns: 'plugin' })}
        </Badge>
      )}
      {showAction && !renaming && (
        <div className="relative z-1 ms-2 flex shrink-0 items-center">
          {!credential.is_default &&
            !disableSetDefault &&
            !credential.not_allowed_to_use &&
            !isBorrowed && (
              <Button
                size="small"
                disabled={disabled || !canUseCredential}
                onClick={(e) => {
                  e.stopPropagation()
                  onSetDefault?.(credential.id)
                }}
              >
                {t(($) => $['auth.setDefault'], { ns: 'plugin' })}
              </Button>
            )}
          {!disableRename &&
            !credential.from_enterprise &&
            !credential.not_allowed_to_use &&
            !isBorrowed && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['operation.rename'], { ns: 'common' })}
                      disabled={disabled || !canManageCredential}
                      onClick={(e) => {
                        e.stopPropagation()
                        setRenaming(true)
                        setRenameValue(credential.name)
                      }}
                    >
                      <span
                        aria-hidden="true"
                        className="i-ri-edit-line size-4 text-text-tertiary"
                      />
                    </IconButton>
                  }
                />
                <TooltipContent>{t(($) => $['operation.rename'], { ns: 'common' })}</TooltipContent>
              </Tooltip>
            )}
          {!isOAuth &&
            !disableEdit &&
            !credential.from_enterprise &&
            !credential.not_allowed_to_use &&
            !isBorrowed && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                      disabled={disabled || !canManageCredential}
                      onClick={(e) => {
                        e.stopPropagation()
                        onEdit?.(credential.id, {
                          ...credential.credentials,
                          __name__: credential.name,
                          __credential_id__: credential.id,
                        })
                      }}
                    >
                      <span
                        aria-hidden="true"
                        className="i-ri-equalizer-2-line size-4 text-text-tertiary"
                      />
                    </IconButton>
                  }
                />
                <TooltipContent>{t(($) => $['operation.edit'], { ns: 'common' })}</TooltipContent>
              </Tooltip>
            )}
          {!disableDelete && !credential.from_enterprise && !isBorrowed && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                    className="hover:bg-transparent"
                    disabled={disabled || !canManageCredential}
                    onClick={(e) => {
                      e.stopPropagation()
                      onDelete?.(credential.id)
                    }}
                  >
                    <span
                      aria-hidden="true"
                      className="i-ri-delete-bin-line size-4 text-text-tertiary hover:text-text-destructive"
                    />
                  </IconButton>
                }
              />
              <TooltipContent>{t(($) => $['operation.delete'], { ns: 'common' })}</TooltipContent>
            </Tooltip>
          )}
        </div>
      )}
    </div>
  )

  if (credential.not_allowed_to_use) {
    return (
      <Tooltip>
        <TooltipTrigger render={CredentialItem} />
        <TooltipContent>
          {t(($) => $['auth.customCredentialUnavailable'], { ns: 'plugin' })}
        </TooltipContent>
      </Tooltip>
    )
  }

  return CredentialItem
}

export default memo(Item)
