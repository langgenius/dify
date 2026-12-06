'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FC } from 'react'
import type { Recipient } from '@/app/components/workflow/nodes/human-input/types'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { getAvatarInitial } from '@/utils/avatar'

const i18nPrefix = 'nodes.humanInput'

type MemberInfoProps = Readonly<{
  account: AccountWithRoleResponse
  email: string
  className?: string
}>

export const MemberInfo = ({ account, email, className }: MemberInfoProps) => {
  const { t } = useTranslation(['workspaceMembers'])

  return (
    <span className={cn('flex min-w-0 items-center gap-2', className)}>
      <Avatar size="sm" aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(account.name)}</AvatarFallback>
        <AvatarImage src={account.avatar_url || undefined} alt="" />
      </Avatar>
      <span className="min-w-0 grow">
        <span className="block system-sm-medium text-text-secondary">
          {account.name}
          {account.status === 'pending' && (
            <span className="ms-1 system-xs-medium text-text-warning">
              {t(($) => $['members.invited'], { ns: 'workspaceMembers' })}
            </span>
          )}
          {email === account.email && (
            <span className="system-xs-regular text-text-tertiary">
              {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
            </span>
          )}
        </span>
        <span className="block system-xs-regular text-text-tertiary">{account.email}</span>
      </span>
    </span>
  )
}

type Props = Readonly<{
  value: Recipient[]
  searchValue: string
  list: AccountWithRoleResponse[]
  onSelect: (value: string) => void
  email: string
}>

export const MemberList: FC<Props> = ({ searchValue, list, value, onSelect, email }) => {
  const { t } = useTranslation(['workflowHumanInput'])

  const filteredList = useMemo(() => {
    if (!searchValue) return list
    const query = searchValue.toLowerCase()
    return list.filter(
      (account) =>
        (account.name || '').toLowerCase().includes(query) ||
        (account.email || '').toLowerCase().includes(query),
    )
  }, [list, searchValue])

  if (filteredList.length === 0) return null

  return (
    <div className="min-w-[320px] rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs">
      <div className="max-h-62 overflow-y-auto p-1">
        {filteredList.map((account) => {
          const isSelected = value.some((item) => item.user_id === account.id)

          return (
            <button
              type="button"
              key={account.id}
              disabled={isSelected}
              className={cn(
                'group flex w-full appearance-none items-center gap-2 rounded-lg border-none bg-transparent py-1 ps-2 pe-3 text-start outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                isSelected && 'cursor-default bg-transparent hover:bg-transparent',
              )}
              onClick={() => onSelect(account.id)}
            >
              <MemberInfo
                account={account}
                email={email}
                className={cn('grow', isSelected && 'opacity-50')}
              />
              {!isSelected && (
                <span className="hidden system-xs-medium text-text-accent group-hover:block">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.add`], {
                    ns: 'workflowHumanInput',
                  })}
                </span>
              )}
              {isSelected && (
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.added`], {
                    ns: 'workflowHumanInput',
                  })}
                </span>
              )}
            </button>
          )
        })}
      </div>
    </div>
  )
}
