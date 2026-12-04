import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'

export function SliderHeroDemo() {
  return (
    <Slider
      defaultValue={0.7}
      min={0}
      max={2}
      step={0.1}
      largeStep={0.5}
      locale="en-US"
      format={{ minimumFractionDigits: 1 }}
      className="w-full max-w-80 flex-col gap-1"
    >
      <div className="flex items-center justify-between gap-2">
        <SliderLabel>Temperature</SliderLabel>
        <SliderValue className="shrink-0 system-sm-medium text-text-secondary tabular-nums" />
      </div>
      <SliderControl>
        <SliderTrack>
          <SliderIndicator />
          <SliderThumb />
        </SliderTrack>
      </SliderControl>
      <div className="flex justify-between gap-2 system-xs-regular text-text-tertiary">
        <span>Precise</span>
        <span>Creative</span>
      </div>
    </Slider>
  )
}
