'use client'
import type { ChangeEvent } from 'react'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
} from '@langgenius/dify-ui/slider'
import { memo, useCallback } from 'react'

export type InputNumberWithSliderProps = {
  label: string
  value: number
  defaultValue?: number
  min?: number
  max?: number
  readonly?: boolean
  onChange: (value: number) => void
}

function InputNumberWithSlider({
  label,
  value,
  defaultValue = 0,
  min,
  max,
  readonly,
  onChange,
}: InputNumberWithSliderProps) {
  const sliderValue = Number.isFinite(value) ? value : (min ?? 0)

  const handleBlur = useCallback(() => {
    if (value === undefined || value === null || Number.isNaN(value)) {
      onChange(defaultValue)
      return
    }
    if (max !== undefined && value > max) {
      onChange(max)
      return
    }
    if (min !== undefined && value < min) onChange(min)
  }, [defaultValue, max, min, onChange, value])

  const handleChange = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      onChange(Number.parseFloat(e.target.value))
    },
    [onChange],
  )

  return (
    <Fieldset>
      <FieldsetLegend className="sr-only">{label}</FieldsetLegend>
      <div className="flex h-8 items-center justify-between space-x-2">
        <input
          aria-label={label}
          value={Number.isFinite(value) ? value : ''}
          className="block h-8 w-12 shrink-0 appearance-none rounded-lg bg-components-input-bg-normal ps-3 text-[13px] text-components-input-text-filled outline-hidden"
          type="number"
          min={min}
          max={max}
          step={1}
          onChange={handleChange}
          onBlur={handleBlur}
          disabled={readonly}
        />
        <Slider
          className="grow"
          value={sliderValue}
          min={min}
          max={max}
          step={1}
          onValueChange={onChange}
          disabled={readonly}
        >
          <SliderLabel className="sr-only">{label}</SliderLabel>
          <SliderControl>
            <SliderTrack>
              <SliderIndicator />
              <SliderThumb />
            </SliderTrack>
          </SliderControl>
        </Slider>
      </div>
    </Fieldset>
  )
}
export default memo(InputNumberWithSlider)
