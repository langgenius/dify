'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'

export const MemberOption = ({
  account,
  email,
}: {
  account: AccountWithRoleResponse
  email: string
}) => {
  const { t } = useTranslation(['workspaceMembers'])

  return (
    <>
      <Avatar size="sm" aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(account.name)}</AvatarFallback>
        <AvatarImage src={account.avatar_url || undefined} alt="" />
      </Avatar>
      <div className="min-w-0 grow">
        <div className="truncate system-sm-medium text-text-secondary">
          {account.name}
          {account.status === 'pending' ? (
            <span className="ms-1 system-xs-medium text-text-warning">
              {t(($) => $['members.invited'], { ns: 'workspaceMembers' })}
            </span>
          ) : null}
          {email === account.email ? (
            <span className="system-xs-regular text-text-tertiary">
              {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
            </span>
          ) : null}
        </div>
        <div dir="ltr" className="truncate system-xs-regular text-text-tertiary">
          {account.email}
        </div>
      </div>
    </>
  )
}
