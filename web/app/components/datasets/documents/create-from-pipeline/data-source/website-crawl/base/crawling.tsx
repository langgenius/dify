'use client'
import { CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { CrawledResultItemSkeleton } from './crawled-result-item'

type CrawlingProps = {
  className?: string
  crawledNum: number
  totalNum: number
  isMultipleChoice?: boolean
}

const Crawling = ({
  className = '',
  crawledNum,
  totalNum,
  isMultipleChoice = true,
}: CrawlingProps) => {
  const { t } = useTranslation(['datasetCreation'])

  return (
    <div className={cn('flex flex-col gap-y-2', className)}>
      <div role="status" className="pt-2 system-sm-medium text-text-primary">
        {t(($) => $['stepOne.website.totalPageScraped'], { ns: 'datasetCreation' })} {crawledNum}/
        {totalNum}
      </div>
      <div className="overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg">
        {isMultipleChoice && (
          <div className="flex items-center gap-x-2 px-4 py-2">
            <CheckboxSkeleton />
            <SkeletonText className="w-14 system-sm-medium" />
          </div>
        )}
        <div className="flex flex-col gap-y-px border-t border-divider-subtle bg-background-default-subtle p-2">
          {Array.from({ length: 4 }, (_, index) => (
            <CrawledResultItemSkeleton key={index} isMultipleChoice={isMultipleChoice} />
          ))}
        </div>
      </div>
    </div>
  )
}
export default memo(Crawling)
