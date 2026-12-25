import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { ROLE_TABLE_COLUMNS, RoleTable } from './role-table'

export function RoleTableSkeleton() {
  const { t } = useTranslation(['permission'])

  return (
    <RoleTable isBusy>
      <tbody>
        <tr>
          <th
            scope="rowgroup"
            colSpan={ROLE_TABLE_COLUMNS}
            className="ps-3 pt-5 pb-1 text-start system-xs-semibold text-text-tertiary"
          >
            {t(($) => $['role.groups.builtin'])}
          </th>
        </tr>
        {/* Every workspace comes with five roles. */}
        {Array.from({ length: 5 }, (_, index) => (
          <tr key={index} className="border-b border-divider-subtle">
            <td className="py-3 ps-3 pe-4">
              <SkeletonText className="w-20 system-sm-semibold" />
              {/* The owner and the admin say that they manage members and roles. */}
              {index < 2 && <SkeletonText className="mt-0.5 w-28 system-xs-medium" />}
              <SkeletonText className="mt-0.5 w-44 system-xs-regular" />
              <SkeletonText className="w-24 system-xs-regular" />
            </td>
            {Array.from({ length: 3 }, (_, column) => (
              <td key={column} className="pe-3">
                <SkeletonText className="w-16 system-xs-regular" />
              </td>
            ))}
            <td>
              <SkeletonText className="w-3 system-xs-regular" />
            </td>
            <td />
          </tr>
        ))}
      </tbody>
    </RoleTable>
  )
}
