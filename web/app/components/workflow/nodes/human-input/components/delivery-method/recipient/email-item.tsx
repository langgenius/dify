import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { ComboboxChip, ComboboxChipRemove } from '@langgenius/dify-ui/combobox'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'

type Props = {
  email: string
  data: { email?: string; name?: string; avatar_url?: string | null }
  disabled?: boolean
  isError: boolean
}

const EmailItem = ({ email, data, disabled = false, isError }: Props) => {
  const { t } = useTranslation(['workspaceMembers', 'workflow'])
  const isCurrentUser = email === data.email
  const label = isCurrentUser ? data.name : data.email

  return (
    <ComboboxChip
      aria-description={
        disabled
          ? undefined
          : t(($) => $['nodes.humanInputV2.recipients.removeHint'], { ns: 'workflow' })
      }
      className={cn(
        'h-6 rounded-full border border-components-panel-border-subtle bg-components-badge-white-to-dark p-1 system-xs-regular text-text-primary shadow-xs',
        isError && 'border-state-destructive-hover-alt bg-state-destructive-hover',
      )}
    >
      {isError && (
        <span aria-hidden="true" className="i-ri-error-warning-fill size-4 text-text-destructive" />
      )}
      {!isError && (
        <Avatar size="xxs" aria-hidden="true">
          <AvatarFallback>{getAvatarInitial(data.name || data.email)}</AvatarFallback>
          <AvatarImage src={data.avatar_url || undefined} alt="" />
        </Avatar>
      )}
      <div title={data.email} className="max-w-125 truncate">
        {label}
        {isCurrentUser && (
          <span className="text-text-tertiary">
            {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
          </span>
        )}
      </div>
      {!disabled && (
        <ComboboxChipRemove
          aria-label={t(($) => $['nodes.humanInputV2.recipients.remove'], {
            ns: 'workflow',
            recipient: label ?? '',
          })}
          className="size-4 text-text-quaternary hover:bg-transparent hover:text-text-tertiary"
        >
          <span aria-hidden="true" className="i-ri-close-circle-fill size-4" />
        </ComboboxChipRemove>
      )}
    </ComboboxChip>
  )
}

export default EmailItem
