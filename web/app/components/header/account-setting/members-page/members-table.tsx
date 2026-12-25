import type { ReactNode } from 'react'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

type MembersTableProps = {
  canManage: boolean
  roleHeader: 'multiple' | 'single' | 'loading'
  children: ReactNode
}

export function MembersTable({ canManage, roleHeader, children }: MembersTableProps) {
  const { t } = useTranslation(['workspaceMembers'])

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
            {roleHeader === 'loading' ? (
              <SkeletonText className="w-12 system-xs-medium-uppercase" />
            ) : roleHeader === 'multiple' ? (
              t(($) => $['members.roles'], { ns: 'workspaceMembers' })
            ) : (
              t(($) => $['members.role'], { ns: 'workspaceMembers' })
            )}
          </th>
          {canManage && <td />}
        </tr>
      </thead>
      {children}
    </table>
  )
}
