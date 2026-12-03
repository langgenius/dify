import { Spinner } from '@langgenius/dify-ui/spinner'
import * as React from 'react'

export function SpinnerHeroDemo() {
  const labelId = React.useId()

  return (
    <div className="flex w-full max-w-80 items-center gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <span aria-hidden="true" className="i-ri-book-2-line size-5 shrink-0 text-text-tertiary" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate system-sm-semibold text-text-primary">Product handbook</span>
        <span id={labelId} className="truncate system-xs-regular text-text-tertiary">
          Indexing 12 documents
        </span>
      </div>
      <Spinner aria-labelledby={labelId} />
    </div>
  )
}
