import type { DatasetCardItem } from '../types'
import * as React from 'react'

type DescriptionProps = {
  dataset: DatasetCardItem
}

const Description = ({ dataset }: DescriptionProps) => (
  <div className="px-4 py-1 system-xs-regular text-text-tertiary">
    <div className="line-clamp-2 min-h-8" title={dataset.description ?? undefined}>
      {dataset.description}
    </div>
  </div>
)

export default React.memo(Description)
