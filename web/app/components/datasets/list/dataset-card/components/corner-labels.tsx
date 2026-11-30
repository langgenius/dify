import type { DatasetCardItem } from '../types'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

type CornerLabelsProps = {
  dataset: DatasetCardItem
  id?: string
}

const CornerLabels = ({ dataset, id }: CornerLabelsProps) => {
  const { t } = useTranslation(['dataset'])

  if (dataset.embedding_available) return null

  return (
    <div className="pointer-events-none absolute inset-e-0 top-[-0.5px] flex h-5 items-start overflow-hidden">
      <div className="h-5 w-3 bg-background-section-burn [clip-path:polygon(0_0,100%_0,100%_100%)] rtl:-scale-x-100" />
      <div
        id={id}
        className="flex h-5 items-center bg-background-section-burn ps-0.5 pe-2 system-2xs-medium-uppercase text-text-tertiary"
      >
        {t(($) => $['cornerLabel.unavailable'], { ns: 'dataset' })}
      </div>
    </div>
  )
}

export default React.memo(CornerLabels)
