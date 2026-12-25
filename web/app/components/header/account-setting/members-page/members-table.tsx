import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

type MembersTableProps = {
  canManage: boolean
  allowMultipleRoles?: boolean
  children: ReactNode
}

export function MembersTable({ canManage, allowMultipleRoles, children }: MembersTableProps) {
  const { t } = useTranslation(['workspaceMembers'])
  const { data: rbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ rbac_enabled }) => rbac_enabled,
  })
  const showMultipleRoles = allowMultipleRoles ?? rbacEnabled

  return (
    <table className="w-full min-w-150 table-fixed">
      <colgroup>
        <col className="w-65" />
        <col className="w-30" />
        <col />
        {canManage && <col className="w-12" />}
      </colgroup>
      <thead>
        <tr className="border-b border-divider-regular">
          <th className="px-3 py-1.75 system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['members.name'], { ns: 'workspaceMembers' })}
          </th>
          <th className="py-1.75 system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['members.lastActive'], { ns: 'workspaceMembers' })}
          </th>
          <th className="px-3 py-1.75 system-xs-medium-uppercase text-text-tertiary">
            {showMultipleRoles
              ? t(($) => $['members.roles'], { ns: 'workspaceMembers' })
              : t(($) => $['members.role'], { ns: 'workspaceMembers' })}
          </th>
          {canManage && <td />}
        </tr>
      </thead>
      {children}
    </table>
  )
}
