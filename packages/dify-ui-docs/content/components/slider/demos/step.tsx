import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'

export function SliderStepDemo() {
  return (
    <Slider
      defaultValue={0.5}
      min={0}
      max={1}
      step={0.05}
      largeStep={0.25}
      locale="en-US"
      format={{ minimumFractionDigits: 2 }}
      className="w-80 flex-col gap-1"
    >
      <div className="flex items-center justify-between">
        <SliderLabel>Score threshold</SliderLabel>
        <SliderValue className="system-sm-medium text-text-secondary tabular-nums" />
      </div>
      <SliderControl>
        <SliderTrack>
          <SliderIndicator />
          <SliderThumb />
        </SliderTrack>
      </SliderControl>
    </Slider>
  )
}
