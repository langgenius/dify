import type {
  AlertActionsProps,
  AlertCloseProps,
  AlertDescriptionProps,
  AlertProps,
  AlertTitleProps,
} from '@langgenius/dify-ui/alert'
import type * as React from 'react'
import {
  Alert,
  AlertActions,
  AlertClose,
  AlertDescription,
  AlertTitle,
} from '@langgenius/dify-ui/alert'
import { expectTypeOf } from 'vite-plus/test'

export function alertTypeContracts(
  divRef: React.Ref<HTMLDivElement>,
  buttonRef: React.Ref<HTMLButtonElement>,
) {
  expectTypeOf<AlertProps['type']>().toEqualTypeOf<'info' | 'success' | 'warning' | 'error'>()
  expectTypeOf<AlertCloseProps['aria-label']>().toEqualTypeOf<string>()
  expectTypeOf<
    Extract<keyof AlertCloseProps, 'children' | 'size' | 'variant' | 'tone'>
  >().toBeNever()
  expectTypeOf<Extract<keyof AlertCloseProps, 'aria-labelledby'>>().toEqualTypeOf<never>()
  expectTypeOf<AlertActionsProps>().toEqualTypeOf<React.ComponentProps<'div'>>()

  const checkTitleProps = (props: AlertTitleProps) => props.render
  const checkDescriptionProps = (props: AlertDescriptionProps) => props.render
  const checkSpreadCloseAriaProps = (
    ariaProps: Pick<React.AriaAttributes, 'aria-describedby' | 'aria-controls'>,
  ) => <AlertClose {...ariaProps} aria-label="Dismiss alert" />

  const composed = (
    <Alert type="warning" role="note" ref={divRef}>
      <AlertTitle render={(props) => <h2 {...props}>{props.children}</h2>} ref={divRef}>
        Connection updated
      </AlertTitle>
      <AlertDescription render={<p />} className="text-text-secondary">
        Review the latest settings before saving.
      </AlertDescription>
      <AlertActions ref={divRef} className="justify-end">
        <button type="button">Review</button>
      </AlertActions>
      <AlertClose ref={buttonRef} aria-label="Dismiss alert" onClick={() => {}} />
    </Alert>
  )

  const variants = [
    <Alert key="info" type="info">
      <AlertTitle render={(props) => <span {...props} />}>Info</AlertTitle>
      <AlertDescription render={(props) => <span {...props} />}>Details</AlertDescription>
    </Alert>,
    <Alert key="success" type="success">
      <AlertTitle render={<div />}>Success</AlertTitle>
    </Alert>,
    <Alert key="error" type="error">
      <AlertTitle>Error</AlertTitle>
    </Alert>,
  ]

  const missingType = (
    // @ts-expect-error Alert requires an explicit semantic type.
    <Alert>
      <AlertTitle>Missing type</AlertTitle>
    </Alert>
  )

  const invalidType = (
    // @ts-expect-error Only info, success, warning, and error alert types are supported.
    <Alert type="neutral">
      <AlertTitle>Invalid type</AlertTitle>
    </Alert>
  )

  const nullType = (
    // @ts-expect-error Alert type cannot be null.
    <Alert type={null}>
      <AlertTitle>Null type</AlertTitle>
    </Alert>
  )

  // @ts-expect-error AlertClose requires an aria-label.
  const closeMissingLabel = <AlertClose />

  // @ts-expect-error AlertClose requires an aria-label even when aria-labelledby is provided.
  const closeLabelledBy = <AlertClose aria-labelledby="close-label" />

  const closePropsWithLabelledBy: AlertCloseProps = {
    'aria-label': 'Dismiss',
    // @ts-expect-error AlertClose omits aria-labelledby from AlertCloseProps.
    'aria-labelledby': 'close-label',
  }

  // @ts-expect-error AlertClose owns its close glyph and forbids children.
  const closeWithChildren = <AlertClose aria-label="Dismiss">Close</AlertClose>

  // @ts-expect-error AlertClose fixes its IconButton size internally.
  const closeWithSize = <AlertClose aria-label="Dismiss" size="sm" />

  // @ts-expect-error AlertClose fixes its IconButton variant internally.
  const closeWithVariant = <AlertClose aria-label="Dismiss" variant="primary" />

  // @ts-expect-error AlertClose fixes its IconButton tone internally.
  const closeWithTone = <AlertClose aria-label="Dismiss" tone="destructive" />

  return {
    checkDescriptionProps,
    checkSpreadCloseAriaProps,
    checkTitleProps,
    closeLabelledBy,
    closeMissingLabel,
    closePropsWithLabelledBy,
    closeWithChildren,
    closeWithSize,
    closeWithTone,
    closeWithVariant,
    composed,
    invalidType,
    missingType,
    nullType,
    variants,
  }
}
