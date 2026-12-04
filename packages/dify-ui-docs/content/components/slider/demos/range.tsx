import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'

type LatencyRange = readonly [number, number]

export function SliderRangeDemo() {
  return (
    <Slider<LatencyRange>
      defaultValue={[2, 8]}
      min={0}
      max={30}
      locale="en-US"
      format={{ style: 'unit', unit: 'second', unitDisplay: 'narrow' }}
      className="w-full max-w-80 flex-col gap-1"
    >
      <div className="flex items-center justify-between gap-2">
        <SliderLabel>Latency</SliderLabel>
        <SliderValue className="shrink-0 system-sm-medium text-text-secondary tabular-nums" />
      </div>
      <SliderControl>
        <SliderTrack>
          <SliderIndicator />
          <SliderThumb index={0} aria-label="Minimum latency" />
          <SliderThumb index={1} aria-label="Maximum latency" />
        </SliderTrack>
      </SliderControl>
    </Slider>
  )
}
