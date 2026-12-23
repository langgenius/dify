'use client'

import type { ResourceAccessTokenRowResponse } from '@dify/contracts/api/console/resource-access-tokens/types.gen'
import type { TokenTableRow } from './types'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import ResourceAccessTokenRow from './token-table-row'

const getTokenRows = (rows: ResourceAccessTokenRowResponse[]) => {
  const rowMap = new Map<string, TokenTableRow>()

  rows.forEach((row) => {
    const tokenRow = rowMap.get(row.token_id)
    if (tokenRow) {
      tokenRow.relations.push(row)
      return
    }

    rowMap.set(row.token_id, {
      tokenId: row.token_id,
      name: row.name,
      maskedToken: row.masked_token,
      createdAt: row.created_at,
      relations: [row],
    })
  })

  return Array.from(rowMap.values())
}

export default function ResourceAccessTokenTable({
  rows,
  isPending,
  onEdit,
  deletionDisabled,
}: {
  rows: ResourceAccessTokenRowResponse[] | undefined
  isPending: boolean
  onEdit: (row: TokenTableRow) => void
  deletionDisabled: boolean
}) {
  const { t } = useTranslation(['accountSettings'])
  const tokenRows = useMemo(() => getTokenRows(rows ?? []), [rows])

  return (
    <div className="max-h-[min(32rem,60vh)] overflow-auto overscroll-contain">
      <table className="w-full min-w-150 table-fixed" aria-busy={isPending || undefined}>
        <colgroup>
          <col className="w-1/6" />
          <col className="w-1/4" />
          <col />
          <col className="w-44" />
          <col className="w-16" />
        </colgroup>
        <thead className="sticky top-0 z-10 bg-components-panel-bg system-xs-medium-uppercase text-text-tertiary">
          <tr className="border-b border-divider-subtle">
            <th scope="col" className="pe-4 pb-3">
              {t(($) => $['resourceAccessToken.name'], { ns: 'accountSettings' })}
            </th>
            <th scope="col" className="pe-4 pb-3">
              {t(($) => $['resourceAccessToken.token'], { ns: 'accountSettings' })}
            </th>
            <th scope="col" className="pe-4 pb-3">
              {t(($) => $['resourceAccessToken.accessibleResources'], {
                ns: 'accountSettings',
              })}
            </th>
            <th scope="col" className="pe-4 pb-3">
              {t(($) => $['resourceAccessToken.createdColumn'], { ns: 'accountSettings' })}
            </th>
            <th scope="col" className="pb-3">
              {t(($) => $['resourceAccessToken.actions'], { ns: 'accountSettings' })}
            </th>
          </tr>
        </thead>
        <tbody>
          {isPending &&
            Array.from({ length: 3 }, (_, index) => (
              <tr key={index} className="border-b border-divider-subtle last:border-b-0">
                <td className="h-12 pe-4">
                  <SkeletonText className="w-20 system-md-regular" />
                </td>
                <td className="pe-4">
                  <SkeletonText className="w-32 system-md-regular" />
                </td>
                <td className="pe-4">
                  <SkeletonText className="w-24 system-md-regular" />
                </td>
                <td className="pe-4">
                  <SkeletonText className="w-28 system-md-regular" />
                </td>
                <td>
                  <div className="flex items-center gap-1">
                    <Skeleton className="size-5 rounded-md" />
                    <Skeleton className="size-5 rounded-md" />
                  </div>
                </td>
              </tr>
            ))}
          {!isPending &&
            tokenRows.map((row) => (
              <ResourceAccessTokenRow
                key={row.tokenId}
                row={row}
                onEdit={onEdit}
                deletionDisabled={deletionDisabled}
              />
            ))}
          {!isPending && tokenRows.length === 0 && (
            <tr>
              <td colSpan={5} className="p-10 text-center system-sm-regular text-text-tertiary">
                {t(($) => $['resourceAccessToken.empty'], { ns: 'accountSettings' })}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}
