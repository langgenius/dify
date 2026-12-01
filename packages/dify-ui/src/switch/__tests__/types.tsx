import type { SwitchProps } from '@langgenius/dify-ui/switch'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'
import * as React from 'react'

function SwitchTypeExamples() {
  const onCheckedChange: NonNullable<SwitchProps['onCheckedChange']> = (checked, details) => {
    if (checked) details.cancel()
  }

  return (
    <React.Fragment>
      <Switch defaultChecked onCheckedChange={onCheckedChange} />
      <Switch checked={false} size={undefined} onCheckedChange={(checked) => void checked} />
      <SwitchSkeleton size="sm" />
      {/* @ts-expect-error the composite owns its thumb and loading indicator */}
      <Switch>Custom thumb</Switch>
      {/* @ts-expect-error Switch variant props do not accept null. */}
      <Switch size={null} />
      {/* @ts-expect-error SwitchSkeleton variant props do not accept null. */}
      <SwitchSkeleton size={null} />
    </React.Fragment>
  )
}

void SwitchTypeExamples
