import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import * as React from 'react'

export function InfotipVisibleTopicDemo() {
  const labelId = React.useId()

  return (
    <div className="flex w-56 flex-col gap-1 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4">
      <div className="flex items-center gap-1 system-xs-medium-uppercase text-text-tertiary">
        <span id={labelId}>Average response time</span>
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} size="sm" />
          <InfotipContent aria-labelledby={labelId} className="w-60">
            Time from receiving a message to sending the last token, averaged over the selected
            period.
          </InfotipContent>
        </Infotip>
      </div>
      <span className="title-2xl-semi-bold text-text-primary">1.8 s</span>
    </div>
  )
}
