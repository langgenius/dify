import { Spinner } from '@langgenius/dify-ui/spinner'
import * as React from 'react'

export function SpinnerHeroDemo() {
  const labelId = React.useId()

  return (
    <div className="flex items-center gap-2">
      <Spinner aria-labelledby={labelId} />
      <span id={labelId} className="system-sm-regular text-text-secondary">
        Indexing documents…
      </span>
    </div>
  )
}
