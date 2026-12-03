import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

export function InfotipHeroDemo() {
  const labelId = React.useId()

  return (
    <div className="flex items-center gap-1 system-sm-medium text-text-secondary">
      <span id={labelId}>Chunk overlap</span>
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} />
        <InfotipContent aria-labelledby={labelId} className="w-60">
          Repeats the end of each chunk at the start of the next one, so sentences that cross a
          boundary keep their context.
        </InfotipContent>
      </Infotip>
    </div>
  )
}
