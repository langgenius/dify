'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { CrawledResultItemSkeleton } from './crawled-result-item'

type Props = {
  className?: string
  crawledNum: number
  totalNum: number
}

const Crawling = ({ className = '', crawledNum, totalNum }: Props) => {
  const { t } = useTranslation(['datasetCreation'])

  return (
    <div
      className={cn(
        className,
        'border-t-[0.5px] border-divider-regular shadow-xs shadow-shadow-shadow-3',
      )}
    >
      <div role="status" className="flex h-8.5 items-center px-4 text-xs text-text-tertiary">
        {t(($) => $['stepOne.website.totalPageScraped'], { ns: 'datasetCreation' })} {crawledNum}/
        {totalNum}
      </div>
      <div className="p-2">
        {Array.from({ length: 4 }, (_, index) => (
          <CrawledResultItemSkeleton key={index} />
        ))}
      </div>
    </div>
  )
}
export default memo(Crawling)
