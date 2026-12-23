'use client'
import type { CrawlResultItem as CrawlResultItemType } from '@/models/datasets'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox, CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Radio, RadioSkeleton } from '@langgenius/dify-ui/radio-group'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'

type CrawledResultItemProps = {
  payload: CrawlResultItemType
  isChecked: boolean
  onCheckChange: (checked: boolean) => void
  isPreview: boolean
  showPreview: boolean
  onPreview: () => void
  isMultipleChoice?: boolean
}

const CrawledResultItem = ({
  payload,
  isChecked,
  onCheckChange,
  isPreview,
  onPreview,
  showPreview,
  isMultipleChoice = true,
}: CrawledResultItemProps) => {
  const { t } = useTranslation(['datasetCreation'])
  const controlId = useId()

  return (
    <div
      className={cn(
        'relative flex gap-x-2 rounded-lg p-2',
        isPreview ? 'bg-state-base-active' : 'group hover:bg-state-base-hover',
      )}
    >
      {isMultipleChoice ? (
        <Checkbox
          id={controlId}
          className="shrink-0"
          checked={isChecked}
          onCheckedChange={(checked) => onCheckChange(checked)}
        />
      ) : (
        <Radio id={controlId} className="shrink-0" value={payload.source_url} />
      )}
      <label htmlFor={controlId} className="flex min-w-0 grow cursor-pointer flex-col gap-y-0.5">
        <span className="truncate system-sm-medium text-text-secondary" title={payload.title}>
          {payload.title}
        </span>
        <span className="truncate system-xs-regular text-text-tertiary" title={payload.source_url}>
          {payload.source_url}
        </span>
      </label>
      {showPreview && (
        <Button
          size="sm"
          onClick={onPreview}
          className="inset-e-2 top-2 hidden px-1.5 system-xs-medium-uppercase group-hover:absolute group-hover:block"
        >
          {t(($) => $['stepOne.website.preview'], { ns: 'datasetCreation' })}
        </Button>
      )}
    </div>
  )
}

export function CrawledResultItemSkeleton({
  isMultipleChoice,
}: Required<Pick<CrawledResultItemProps, 'isMultipleChoice'>>) {
  return (
    <div className="flex gap-x-2 p-2">
      {isMultipleChoice ? <CheckboxSkeleton /> : <RadioSkeleton />}
      <div className="flex min-w-0 grow flex-col gap-y-0.5">
        <SkeletonText className="w-2/5 system-sm-medium" />
        <SkeletonText className="w-1/2 system-xs-regular" />
      </div>
    </div>
  )
}

export default memo(CrawledResultItem)
