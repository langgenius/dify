'use client'
import type { CrawlResultItem as CrawlResultItemType } from '@/models/datasets'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox, CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'

type Props = {
  payload: CrawlResultItemType
  isChecked: boolean
  isPreview: boolean
  onCheckChange: (checked: boolean) => void
  onPreview: () => void
}

const CrawledResultItem = ({ isPreview, payload, isChecked, onCheckChange, onPreview }: Props) => {
  const { t } = useTranslation(['datasetCreation'])
  const controlId = useId()
  return (
    <div
      className={cn(
        isPreview ? 'bg-state-base-active' : 'group hover:bg-state-base-hover',
        'rounded-lg p-2',
      )}
    >
      <div className="relative flex">
        <div className="flex h-5 items-center">
          <Checkbox
            id={controlId}
            className="me-2 shrink-0"
            checked={isChecked}
            onCheckedChange={(checked) => onCheckChange(checked)}
          />
        </div>
        <label htmlFor={controlId} className="flex min-w-0 grow cursor-pointer flex-col">
          <span className="truncate text-sm font-medium text-text-secondary" title={payload.title}>
            {payload.title}
          </span>
          <span className="mt-0.5 truncate text-xs text-text-tertiary" title={payload.source_url}>
            {payload.source_url}
          </span>
        </label>
        <Button
          onClick={onPreview}
          className="inset-e-0 top-0 hidden h-6 px-1.5 text-xs font-medium uppercase group-hover:absolute group-hover:block"
        >
          {t(($) => $['stepOne.website.preview'], { ns: 'datasetCreation' })}
        </Button>
      </div>
    </div>
  )
}

export function CrawledResultItemSkeleton() {
  return (
    <div className="flex p-2">
      <div className="flex h-5 items-center">
        <CheckboxSkeleton className="me-2" />
      </div>
      <div className="flex min-w-0 grow flex-col">
        <SkeletonText className="w-2/5 text-sm" />
        <SkeletonText className="mt-0.5 w-1/2 text-xs" />
      </div>
    </div>
  )
}

export default memo(CrawledResultItem)
