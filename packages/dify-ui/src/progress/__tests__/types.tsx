import type {
  ProgressCircleProps,
  ProgressIndicatorProps,
  ProgressProps,
} from '@langgenius/dify-ui/progress'
import type * as React from 'react'
import {
  Progress,
  ProgressCircle,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
  ProgressValue,
} from '@langgenius/dify-ui/progress'
import { expectTypeOf } from 'vite-plus/test'

export function progressCircleTypeContracts(divRef: React.Ref<HTMLDivElement>) {
  expectTypeOf<ProgressCircleProps['value']>().toEqualTypeOf<number | null>()
  expectTypeOf<NonNullable<ProgressCircleProps['color']>>().toEqualTypeOf<
    'gray' | 'white' | 'blue' | 'warning' | 'error'
  >()
  expectTypeOf<NonNullable<ProgressCircleProps['size']>>().toEqualTypeOf<
    'small' | 'medium' | 'large'
  >()

  const labelled = (
    <ProgressCircle
      ref={divRef}
      value={42}
      min={0}
      max={100}
      color="blue"
      size="medium"
      circleStrokeWidth={1.5}
      aria-label="Uploading file"
      getAriaValueText={(formattedValue, value) => {
        expectTypeOf(formattedValue).toEqualTypeOf<string>()
        expectTypeOf(value).toEqualTypeOf<number | null>()
        return value === null ? 'Indeterminate' : formattedValue
      }}
      className={(state) => {
        expectTypeOf(state.status).toEqualTypeOf<'indeterminate' | 'progressing' | 'complete'>()
        return state.status === 'complete' ? 'opacity-100' : undefined
      }}
      style={(state) => ({
        opacity: state.status === 'indeterminate' ? 0.8 : 1,
      })}
    />
  )

  const labelledBy = (
    <ProgressCircle
      value={null}
      color="warning"
      size="large"
      aria-labelledby="upload-progress-title"
      render={(props, state) => <div {...props} data-progress-status={state.status} />}
    />
  )

  const allColorsAndSizes = [
    <ProgressCircle key="gray" value={0} color="gray" size="small" aria-label="Gray" />,
    <ProgressCircle key="white" value={50} color="white" size="medium" aria-label="White" />,
    <ProgressCircle key="error" value={100} color="error" size="large" aria-label="Error" />,
  ]

  // @ts-expect-error ProgressCircle requires an accessible name via aria-label or aria-labelledby.
  const unnamed = <ProgressCircle value={42} />

  const conflictingNames = (
    // @ts-expect-error ProgressCircle accepts only one accessible-name source.
    <ProgressCircle value={42} aria-label="Uploading" aria-labelledby="upload-label" />
  )

  const withChildren = (
    // @ts-expect-error ProgressCircle owns its SVG ring and forbids children.
    <ProgressCircle value={42} aria-label="Uploading">
      <span>42%</span>
    </ProgressCircle>
  )

  // @ts-expect-error value is required (pass null for indeterminate state).
  const missingValue = <ProgressCircle aria-label="Uploading" />

  // @ts-expect-error value must be a number or null.
  const stringValue = <ProgressCircle value="42" aria-label="Uploading" />

  // @ts-expect-error size does not accept null.
  const nullSize = <ProgressCircle value={42} aria-label="Uploading" size={null} />

  // @ts-expect-error Only defined size tokens are allowed.
  const invalidSize = <ProgressCircle value={42} aria-label="Uploading" size="xl" />

  // @ts-expect-error color does not accept null.
  const nullColor = <ProgressCircle value={42} aria-label="Uploading" color={null} />

  // @ts-expect-error Only defined color tokens are allowed.
  const invalidColor = <ProgressCircle value={42} aria-label="Uploading" color="green" />

  return {
    allColorsAndSizes,
    conflictingNames,
    invalidColor,
    invalidSize,
    labelled,
    labelledBy,
    missingValue,
    nullColor,
    nullSize,
    stringValue,
    unnamed,
    withChildren,
  }
}

export function progressBarTypeContracts(divRef: React.Ref<HTMLDivElement>) {
  expectTypeOf<ProgressProps['value']>().toEqualTypeOf<number | null>()
  expectTypeOf<ProgressIndicatorProps>().not.toHaveProperty('tone')

  const composed = (
    <Progress ref={divRef} value={42} getAriaValueText={(formattedValue) => formattedValue}>
      <ProgressLabel>Exporting logs</ProgressLabel>
      <ProgressValue />
      <ProgressTrack>
        <ProgressIndicator
          className={(state) => {
            expectTypeOf(state.status).toEqualTypeOf<'indeterminate' | 'progressing' | 'complete'>()
            return undefined
          }}
        />
      </ProgressTrack>
    </Progress>
  )

  // @ts-expect-error value must be a number or null.
  const stringValue = <Progress value="42" />

  return { composed, stringValue }
}
