import type { SheetActions, SheetProps } from '@langgenius/dify-ui/sheet'
import { createSheetHandle, Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

export function sheetActionsTypeContract() {
  const actionsRef = React.createRef<SheetActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<NonNullable<SheetProps['actionsRef']>['current']>()
  return <Sheet actionsRef={actionsRef} />
}

export function sheetPayloadTypeContract() {
  const handle = createSheetHandle<{ id: string }>()
  return (
    <React.Fragment>
      <SheetTrigger handle={handle} payload={{ id: 'plugin' }} />
      {/* @ts-expect-error The payload must match the handle's payload type. */}
      <SheetTrigger handle={handle} payload={{ id: 1 }} />
      <Sheet handle={handle}>
        {({ payload }) => {
          expectTypeOf(payload).toEqualTypeOf<{ id: string } | undefined>()
          return <SheetContent>{payload?.id}</SheetContent>
        }}
      </Sheet>
    </React.Fragment>
  )
}
