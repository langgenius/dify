import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient as RecipientItem } from '../../../types'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { RiCloseCircleFill, RiErrorWarningFill } from '@remixicon/react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'

type Props = Readonly<{
  email: string
  data: AccountWithRoleResponse
  disabled?: boolean
  onDelete: (recipient: RecipientItem) => void
  isError: boolean
}>

const EmailItem = ({ email, data, onDelete, disabled = false, isError }: Props) => {
  const { t } = useTranslation(['workspaceMembers', 'common'])

  return (
    <div
      className={cn(
        'flex h-6 items-center gap-1 rounded-full border border-components-panel-border-subtle bg-components-badge-white-to-dark p-1 shadow-xs',
        isError && 'border-state-destructive-hover-alt bg-state-destructive-hover',
      )}
      onClick={(e) => e.stopPropagation()}
    >
      {isError && <RiErrorWarningFill className="size-4 text-text-destructive" />}
      {!isError && (
        <Avatar size="xxs" aria-hidden="true">
          <AvatarFallback>{getAvatarInitial(data.name || data.email)}</AvatarFallback>
          <AvatarImage src={data.avatar_url || undefined} alt="" />
        </Avatar>
      )}
      <div title={data.email} className="max-w-125 truncate system-xs-regular text-text-primary">
        {email === data.email ? data.name : data.email}
        {email === data.email && (
          <span className="system-xs-regular text-text-tertiary">
            {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
          </span>
        )}
      </div>
      {!disabled && (
        <button
          type="button"
          aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
          className="flex text-text-quaternary hover:text-text-tertiary focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
          onClick={() => onDelete(data as unknown as RecipientItem)}
        >
          <RiCloseCircleFill className="size-4" aria-hidden />
        </button>
      )}
    </div>
  )
}

export default EmailItem
