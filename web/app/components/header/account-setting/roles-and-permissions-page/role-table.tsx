import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { RESOURCE_TYPES } from './access-levels'

export const ROLE_TABLE_COLUMNS = 7

export function RoleTable({ children, isBusy }: { children: ReactNode; isBusy?: boolean }) {
  const { t } = useTranslation(['permission'])

  return (
    <div
      role="region"
      aria-label={t(($) => $['role.workspaceRoles.title'])}
      aria-busy={isBusy}
      className="overflow-x-auto"
    >
      <table className="w-full min-w-170 table-fixed border-collapse text-start">
        <thead>
          <tr className="border-b border-divider-regular text-start system-xs-medium text-text-tertiary">
            <th scope="col" className="py-2 ps-3 pe-4 text-start font-medium">
              {t(($) => $['role.columns.role'])}
            </th>
            {RESOURCE_TYPES.map((resourceType) => (
              <th key={resourceType} scope="col" className="w-28 py-2 pe-2 text-start font-medium">
                <span className="block truncate">{t(($) => $[`group.${resourceType}`])}</span>
              </th>
            ))}
            <th scope="col" className="w-34 py-2 pe-2 text-start font-medium">
              <span className="block truncate">{t(($) => $['role.columns.canManage'])}</span>
            </th>
            <th scope="col" className="w-16 py-2 text-start font-medium">
              <span className="block truncate">{t(($) => $['role.columns.members'])}</span>
            </th>
            <td className="w-14" />
          </tr>
        </thead>
        {children}
      </table>
    </div>
  )
}
