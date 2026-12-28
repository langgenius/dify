import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

export function InfotipHeroDemo() {
  const labelId = React.useId()

  return (
    <div className="flex items-center gap-1">
      <span id={labelId} className="system-sm-medium text-text-secondary">
        Chunk overlap
      </span>
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} className="data-popup-open:text-text-secondary" />
        <InfotipContent aria-labelledby={labelId} className="w-60">
          Repeats the end of each chunk at the start of the next one, so sentences that cross a
          boundary keep their context.
        </InfotipContent>
      </Infotip>
    </div>
  )
}
