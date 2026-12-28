import { Field, FieldDescription } from '@langgenius/dify-ui/field'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'

export function SliderDisabledDemo() {
  return (
    <Field disabled className="w-full max-w-80">
      <Slider defaultValue={3} min={1} max={10} className="flex-col gap-1">
        <div className="flex items-center justify-between gap-2">
          <SliderLabel>Top K</SliderLabel>
          <SliderValue className="shrink-0 system-sm-medium text-text-secondary tabular-nums" />
        </div>
        <SliderControl>
          <SliderTrack>
            <SliderIndicator />
            <SliderThumb />
          </SliderTrack>
        </SliderControl>
      </Slider>
      <FieldDescription>Set by the knowledge base retrieval settings.</FieldDescription>
    </Field>
  )
}
