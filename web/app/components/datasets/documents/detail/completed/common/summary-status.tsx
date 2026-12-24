import { Badge } from '@langgenius/dify-ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'

type SummaryStatusProps = {
  status: string
}

const SummaryStatus = ({ status }: SummaryStatusProps) => {
  const { t } = useTranslation(['datasetDocuments'])

  const tip = useMemo(() => {
    if (status === 'SUMMARIZING') {
      return t(($) => $['list.summary.generatingSummary'], { ns: 'datasetDocuments' })
    }
    return ''
  }, [status, t])

  if (status !== 'SUMMARIZING') return null

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Badge tone="accent">
            <span
              aria-hidden="true"
              className="i-custom-vender-knowledge-search-lines-sparkle size-3"
            />
            {t(($) => $['list.summary.generating'], { ns: 'datasetDocuments' })}
          </Badge>
        }
      />
      <TooltipContent>{tip}</TooltipContent>
    </Tooltip>
  )
}

export default memo(SummaryStatus)
