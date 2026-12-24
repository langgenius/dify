import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { ROLE_TABLE_COLUMNS, RoleTable } from './role-table'

// Every workspace comes with these many roles.
const BUILTIN_ROLE_COUNT = 5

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
        {Array.from({ length: BUILTIN_ROLE_COUNT }, (_, index) => (
          <tr key={index} className="border-b border-divider-subtle">
            <td className="py-3 ps-3 pe-4">
              <SkeletonText className="w-20 system-sm-semibold" />
              <SkeletonText className="mt-0.5 w-44 system-xs-regular" />
            </td>
            {Array.from({ length: 4 }, (_, column) => (
              <td key={column} className="pe-2">
                <SkeletonText className="w-16 system-xs-regular" />
              </td>
            ))}
            <td>
              <Skeleton className="size-6 rounded-full" />
            </td>
            <td />
          </tr>
        ))}
      </tbody>
    </RoleTable>
  )
}
