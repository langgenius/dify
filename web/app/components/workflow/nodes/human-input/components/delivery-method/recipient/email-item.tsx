import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { ComboboxChip, ComboboxChipRemove, ComboboxChipText } from '@langgenius/dify-ui/combobox'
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
      aria-invalid={isError || undefined}
      aria-description={
        disabled
          ? undefined
          : t(($) => $['nodes.humanInputV2.recipients.removeHint'], { ns: 'workflow' })
      }
      className="gap-1 rounded-full ps-1"
    >
      {isError && <span aria-hidden="true" className="i-ri-error-warning-fill size-4 shrink-0" />}
      {!isError && (
        <Avatar size="xxs" aria-hidden="true">
          <AvatarFallback>{getAvatarInitial(data.name || data.email)}</AvatarFallback>
          <AvatarImage src={data.avatar_url || undefined} alt="" />
        </Avatar>
      )}
      <ComboboxChipText title={data.email}>
        {label}
        {isCurrentUser && (
          <span className="text-text-tertiary">
            {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
          </span>
        )}
      </ComboboxChipText>
      {!disabled && (
        <ComboboxChipRemove
          aria-label={t(($) => $['nodes.humanInputV2.recipients.remove'], {
            ns: 'workflow',
            recipient: label ?? '',
          })}
        />
      )}
    </ComboboxChip>
  )
}

export default EmailItem
