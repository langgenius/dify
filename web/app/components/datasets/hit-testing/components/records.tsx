import type {
  DatasetQueryContentResponse,
  DatasetQueryDetailResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { Attachment } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import useTimestamp from '@/hooks/use-timestamp'
import ImageList from '../../common/image-list'

type RecordsProps = {
  records: DatasetQueryDetailResponse[]
  isPlaceholderData?: boolean
  onClickRecord: (record: DatasetQueryDetailResponse) => void
}

const Records = ({ records, isPlaceholderData, onClickRecord }: RecordsProps) => {
  const { t } = useTranslation(['datasetHitTesting'])
  const { formatTime } = useTimestamp()

  const [sortTimeOrder, setTimeOrder] = useState<'asc' | 'desc'>('desc')

  const handleSortTime = useCallback(() => {
    setTimeOrder((prev) => (prev === 'asc' ? 'desc' : 'asc'))
  }, [])

  const sortedRecords = useMemo(() => {
    return [...records].sort((a, b) => {
      return sortTimeOrder === 'asc' ? a.created_at - b.created_at : b.created_at - a.created_at
    })
  }, [records, sortTimeOrder])

  const getImageList = (queries: DatasetQueryContentResponse[]) => {
    const imageQueries = queries
      .filter((query) => query.content_type === 'image_query')
      .map((query) => query.file_info)
      .filter(Boolean) as Attachment[]
    return imageQueries.map((image) => ({
      name: image.name,
      mimeType: image.mime_type,
      sourceUrl: image.source_url,
      size: image.size,
      extension: image.extension,
    }))
  }

  return (
    <div className="grow overflow-y-auto">
      <table className="w-full border-collapse border-0 text-[13px] leading-4 text-text-secondary">
        <thead className="sticky top-0 h-7 text-xs leading-7 font-medium text-text-tertiary uppercase backdrop-blur-[5px]">
          <tr>
            <th className="rounded-s-lg bg-background-section-burn ps-3">
              {t(($) => $['table.header.queryContent'], { ns: 'datasetHitTesting' })}
            </th>
            <th className="w-32 bg-background-section-burn ps-3">
              {t(($) => $['table.header.source'], { ns: 'datasetHitTesting' })}
            </th>
            <th
              className="w-48 rounded-e-lg bg-background-section-burn ps-3"
              aria-sort={sortTimeOrder === 'asc' ? 'ascending' : 'descending'}
            >
              <button
                type="button"
                className="flex items-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
                onClick={handleSortTime}
              >
                {t(($) => $['table.header.time'], { ns: 'datasetHitTesting' })}
                <span
                  aria-hidden="true"
                  className={cn(
                    'ms-0.5 i-ri-arrow-down-line size-3.5',
                    sortTimeOrder === 'asc' ? 'rotate-180' : '',
                  )}
                />
              </button>
            </th>
          </tr>
        </thead>
        <tbody
          aria-busy={isPlaceholderData || undefined}
          className={cn(isPlaceholderData && 'opacity-60 transition-opacity')}
        >
          {sortedRecords.map((record) => {
            const { id, source, created_at, queries } = record
            const content =
              queries.find((query) => query.content_type === 'text_query')?.content || ''
            const images = getImageList(queries)
            return (
              <tr
                key={id}
                className="group cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover"
                onClick={(event) => {
                  if ((event.target as HTMLElement).closest('button, a')) return
                  onClickRecord(record)
                }}
              >
                <td className="max-w-xs p-3 pe-2">
                  <div className="flex flex-col gap-y-1">
                    {content && <div className="line-clamp-2">{content}</div>}
                    {images.length > 0 && (
                      <ImageList images={images} size="md" className="py-1" limit={5} />
                    )}
                  </div>
                </td>
                <td className="w-32 p-3 pe-2">
                  <div className="flex items-center">
                    <span
                      aria-hidden="true"
                      className={cn(
                        'me-1 size-4 text-text-tertiary',
                        source === 'app' ? 'i-ri-apps-2-line' : 'i-ri-focus-2-line',
                      )}
                    />
                    <span className="capitalize">
                      {source.replace('_', ' ').replace('hit testing', 'retrieval test')}
                    </span>
                  </div>
                </td>
                <td className="w-48 p-3 pe-2">
                  <button
                    type="button"
                    className="w-full rounded-sm text-start focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
                    onClick={() => onClickRecord(record)}
                  >
                    {formatTime(
                      created_at,
                      t(($) => $.dateTimeFormat, { ns: 'datasetHitTesting' }) as string,
                    )}
                  </button>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default React.memo(Records)
