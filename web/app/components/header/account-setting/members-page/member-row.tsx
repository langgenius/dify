'use client'
import type { WorkspaceMemberListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { MouseEvent, Ref } from 'react'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useMergedRefs } from '@langgenius/dify-ui/use-merged-refs'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { getAvatarInitial } from '@/utils/avatar'
import { MemberMenu } from './member-menu'
import { RoleBadges } from './role-badges'

type MemberRowProps = {
  ref?: Ref<HTMLTableRowElement>
  member: WorkspaceMemberListItemResponse
  onRemove: (row: HTMLTableRowElement | null) => void
  isCurrentUser: boolean
  canManage: boolean
  canTransferOwnership: boolean
  allowMultipleRoles: boolean
}

export const MemberRow = ({
  ref,
  member,
  onRemove,
  isCurrentUser,
  canManage,
  canTransferOwnership,
  allowMultipleRoles,
}: MemberRowProps) => {
  const { t } = useTranslation(['workspaceMembers'])
  const rowRef = useRef<HTMLTableRowElement>(null)
  const mergedRowRef = useMergedRefs(rowRef, ref)
  const detailsTriggerRef = useRef<HTMLButtonElement>(null)
  const { formatTimeFromNow } = useFormatTimeFromNow()

  const isDisabled = member.member_status === 'disabled'
  const roleNames = (member.roles ?? []).map((role) => role.name)

  const handleRowClick = (event: MouseEvent<HTMLTableRowElement>) => {
    const target = event.target
    if (
      !(target instanceof Element) ||
      !event.currentTarget.contains(target) ||
      target.closest('button, a')
    )
      return
    const selection = event.currentTarget.ownerDocument.getSelection()
    if (selection && !selection.isCollapsed && selection.containsNode(event.currentTarget, true))
      return
    detailsTriggerRef.current?.click()
  }

  return (
    <tr
      ref={mergedRowRef}
      data-testid={`member-row-${member.id}`}
      className="cursor-pointer border-b border-divider-subtle hover:bg-state-base-hover has-[[aria-haspopup=dialog]:focus-visible]:bg-state-base-hover has-[[aria-haspopup=dialog]:focus-visible]:outline-2 has-[[aria-haspopup=dialog]:focus-visible]:-outline-offset-2 has-[[aria-haspopup=dialog]:focus-visible]:outline-state-accent-solid has-[[aria-haspopup=dialog]:focus-visible]:outline-solid has-[[aria-haspopup=menu]:hover]:bg-transparent"
      onClick={handleRowClick}
    >
      <td className="px-3 py-2">
        <div className="flex min-w-0 items-center">
          <Avatar size="sm" className="me-2" aria-hidden="true">
            <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
            <AvatarImage src={member.avatar_url || undefined} alt="" />
          </Avatar>
          <div className="min-w-0">
            <div className="system-sm-medium text-text-secondary">
              <DialogTrigger
                ref={detailsTriggerRef}
                payload={member}
                // oxlint-disable-next-line shadcn/no-restyle -- The enclosing table row paints the row-wide focus outline via :has(:focus-visible).
                className="max-w-full text-start wrap-break-word focus-visible:outline-none"
              >
                {member.name}
              </DialogTrigger>
              {isCurrentUser && (
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['members.you'], { ns: 'workspaceMembers' })}
                </span>
              )}
            </div>
            <div className="system-xs-regular wrap-break-word text-text-tertiary">
              <span dir="ltr">{member.email}</span>
            </div>
          </div>
        </div>
      </td>
      <td className="py-2 system-sm-regular text-text-secondary">
        {formatTimeFromNow(Number(member.last_active_at || member.created_at) * 1000)}
      </td>
      <td className="px-3 py-2">
        <RoleBadges roleNames={roleNames} />
      </td>
      <td className="px-3 py-2">
        <span
          className={cn(
            'flex items-center gap-1 system-xs-semibold-uppercase',
            isDisabled ? 'text-text-tertiary' : 'text-util-colors-green-green-600',
          )}
        >
          <span className="flex size-3 shrink-0 items-center justify-center">
            <StatusDot status={isDisabled ? 'disabled' : 'success'} />
          </span>
          {t(($) => $[isDisabled ? 'members.statusDisabled' : 'members.statusActive'], {
            ns: 'workspaceMembers',
          })}
        </span>
      </td>
      {canManage && (
        <td className="px-3 py-2">
          <MemberMenu
            member={member}
            onRemove={() => onRemove(rowRef.current)}
            isCurrentUser={isCurrentUser}
            canTransferOwnership={canTransferOwnership}
            allowMultipleRoles={allowMultipleRoles}
          />
        </td>
      )}
    </tr>
  )
}
