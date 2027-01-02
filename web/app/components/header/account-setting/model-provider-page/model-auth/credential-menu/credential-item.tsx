import type { Credential } from '../../declarations'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'

type CredentialItemProps = {
  credential: Credential
  disabled?: boolean
  /** Whether this is the current choice. Leave it out when the list marks no choice. */
  isSelected?: boolean
  /** Each action shows only when its handler is given. */
  onSelect?: () => void
  onEdit?: () => void
  onDelete?: () => void
  /** Disables deletion and says why. */
  deleteDisabledReason?: string
}

function CredentialName({
  credential,
  isSelected,
}: Pick<CredentialItemProps, 'credential' | 'isSelected'>) {
  const { t } = useTranslation(['modelProvider'])

  return (
    <>
      <span className="flex w-0 grow items-center gap-1.5">
        {isSelected !== undefined && (
          <span className="size-4">
            {isSelected && (
              <span aria-hidden="true" className="i-ri-check-line size-4 text-text-accent" />
            )}
          </span>
        )}
        <StatusDot
          className="shrink-0"
          size="sm"
          status={credential.not_allowed_to_use ? 'error' : 'success'}
        />
        <span
          className="truncate system-md-regular text-text-secondary"
          title={credential.credential_name}
        >
          {credential.credential_name}
        </span>
      </span>
      {credential.not_allowed_to_use && (
        <span className="ms-2 shrink-0 pe-1 system-xs-medium text-text-destructive">
          {t(($) => $['modelProvider.card.unavailable'], { ns: 'modelProvider' })}
        </span>
      )}
      {credential.from_enterprise && <Badge>Enterprise</Badge>}
    </>
  )
}

export default function CredentialItem({
  credential,
  disabled,
  isSelected,
  onSelect,
  onEdit,
  onDelete,
  deleteDisabledReason,
}: CredentialItemProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const isUnavailable = !!credential.not_allowed_to_use
  const isEditable = !credential.from_enterprise && !isUnavailable

  return (
    <Tooltip disabled={!isUnavailable}>
      <TooltipTrigger
        render={
          <div
            className={cn(
              'group flex h-8 items-center rounded-lg p-1 hover:bg-state-base-hover',
              disabled && 'opacity-50',
            )}
          />
        }
      >
        {onSelect && !isUnavailable ? (
          <button
            type="button"
            className="flex h-full min-w-0 grow items-center rounded-md text-start focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
            disabled={disabled}
            aria-pressed={isSelected}
            onClick={onSelect}
          >
            <CredentialName credential={credential} isSelected={isSelected} />
          </button>
        ) : (
          <div className="flex min-w-0 grow items-center">
            <CredentialName credential={credential} isSelected={isSelected} />
          </div>
        )}
        {isEditable && (onEdit || onDelete) && (
          <div className="ms-2 flex shrink-0 items-center opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
            {onEdit && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                      disabled={disabled}
                      onClick={onEdit}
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
            {onDelete && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                      className="hover:bg-transparent"
                      disabled={disabled || !!deleteDisabledReason}
                      focusableWhenDisabled={!!deleteDisabledReason && !disabled}
                      onClick={onDelete}
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          'i-ri-delete-bin-line size-4 text-text-tertiary',
                          deleteDisabledReason ? 'opacity-50' : 'hover:text-text-destructive',
                        )}
                      />
                    </IconButton>
                  }
                />
                <TooltipContent>
                  {deleteDisabledReason ?? t(($) => $['operation.delete'], { ns: 'common' })}
                </TooltipContent>
              </Tooltip>
            )}
          </div>
        )}
      </TooltipTrigger>
      <TooltipContent>
        {t(($) => $['auth.customCredentialUnavailable'], { ns: 'plugin' })}
      </TooltipContent>
    </Tooltip>
  )
}
