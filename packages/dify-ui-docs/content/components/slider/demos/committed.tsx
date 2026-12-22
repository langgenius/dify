import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'
import * as React from 'react'

const scoreFormat = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

export function SliderCommittedDemo() {
  const [committed, setCommitted] = React.useState(0.5)

  return (
    <div className="flex w-full max-w-80 flex-col gap-2">
      <Slider<number>
        defaultValue={0.5}
        min={0}
        max={1}
        step={0.05}
        largeStep={0.25}
        locale="en-US"
        format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
        onValueCommitted={setCommitted}
        className="flex-col gap-1"
      >
        <div className="flex items-center justify-between gap-2">
          <SliderLabel>Score threshold</SliderLabel>
          <SliderValue className="shrink-0 system-sm-medium text-text-secondary tabular-nums" />
        </div>
        <SliderControl>
          <SliderTrack>
            <SliderIndicator />
            <SliderThumb />
          </SliderTrack>
        </SliderControl>
      </Slider>
      <p className="system-xs-regular text-text-tertiary tabular-nums">
        Applied threshold: {scoreFormat.format(committed)}
      </p>
    </div>
  )
}
