import type { DatasetCardItem } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardStat,
} from '@/app/components/base/resource-card'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'

const EXTERNAL_PROVIDER = 'external'

type DatasetCardFooterProps = {
  dataset: DatasetCardItem
}

const DatasetCardFooter = ({ dataset }: DatasetCardFooterProps) => {
  const { t } = useTranslation(['common', 'dataset'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const isExternalProvider = dataset.provider === EXTERNAL_PROVIDER

  const documentCount = useMemo(() => {
    const availableDocCount = dataset.total_available_documents ?? 0
    if (availableDocCount < dataset.document_count)
      return `${availableDocCount} / ${dataset.document_count}`
    return `${dataset.document_count}`
  }, [dataset.document_count, dataset.total_available_documents])

  const documentCountDescription = useMemo(() => {
    const availableDocCount = dataset.total_available_documents ?? 0
    if (availableDocCount < dataset.document_count)
      return t(($) => $.partialEnabled, {
        ns: 'dataset',
        count: dataset.document_count,
        num: availableDocCount,
      })
    return t(($) => $.docAllEnabled, { ns: 'dataset', count: availableDocCount })
  }, [t, dataset.document_count, dataset.total_available_documents])

  const updatedText = `${t(($) => $.updated, { ns: 'dataset' })} ${formatTimeFromNow(dataset.updated_at * 1000)}`

  return (
    <ResourceCardFooter className="gap-3">
      <Popover>
        <PopoverTrigger
          render={
            <Button
              variant="ghost"
              size="sm"
              className="relative -mx-1 -my-1 min-w-6 shrink-0 px-1 text-text-tertiary"
            />
          }
        >
          <ResourceCardStat icon="i-ri-file-text-fill">{documentCount}</ResourceCardStat>
          <span className="sr-only">{t(($) => $['datasetMenus.documents'], { ns: 'common' })}</span>
        </PopoverTrigger>
        <PopoverContent className="p-3">
          <PopoverTitle className="system-xs-medium text-text-primary">
            {t(($) => $['datasetMenus.documents'], { ns: 'common' })}
          </PopoverTitle>
          <PopoverDescription className="system-xs-regular text-text-secondary">
            {documentCountDescription}
          </PopoverDescription>
        </PopoverContent>
      </Popover>
      {!isExternalProvider && (
        <Popover>
          <PopoverTrigger
            render={
              <Button
                variant="ghost"
                size="sm"
                className="relative -mx-1 -my-1 min-w-6 shrink-0 px-1 text-text-tertiary"
              />
            }
          >
            <ResourceCardStat icon="i-ri-robot-2-fill">{dataset.app_count}</ResourceCardStat>
            <span className="sr-only">{t(($) => $.appCount, { ns: 'dataset' })}</span>
          </PopoverTrigger>
          <PopoverContent className="p-3">
            <PopoverTitle className="system-xs-regular text-text-secondary">
              {`${dataset.app_count} ${t(($) => $.appCount, { ns: 'dataset' })}`}
            </PopoverTitle>
          </PopoverContent>
        </Popover>
      )}
      <ResourceCardFooterSeparator className="text-divider-deep">/</ResourceCardFooterSeparator>
      <ResourceCardFooterText>{updatedText}</ResourceCardFooterText>
    </ResourceCardFooter>
  )
}

export default memo(DatasetCardFooter)
