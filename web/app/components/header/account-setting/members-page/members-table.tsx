import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

type MembersTableProps = {
  canManage: boolean
  children: ReactNode
}

export function MembersTable({ canManage, children }: MembersTableProps) {
  const { t } = useTranslation(['workspaceMembers'])
  const { data: rbacEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ rbac_enabled }) => rbac_enabled,
  })

  return (
    <table className={cn('w-full table-fixed', canManage ? 'min-w-190' : 'min-w-178')}>
      <colgroup>
        <col className="w-65" />
        <col className="w-30" />
        <col />
        <col className="w-40" />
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
            {rbacEnabled
              ? t(($) => $['members.roles'], { ns: 'workspaceMembers' })
              : t(($) => $['members.role'], { ns: 'workspaceMembers' })}
          </th>
          <th scope="col" className="px-3 py-1.75 system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['members.status'], { ns: 'workspaceMembers' })}
          </th>
          {canManage && <td />}
        </tr>
      </thead>
      {children}
    </table>
  )
}
