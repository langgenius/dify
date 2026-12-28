import { Kbd } from '@langgenius/dify-ui/kbd'
import * as React from 'react'

function PlatformModifier() {
  return (
    <React.Fragment>
      <Kbd className="hidden in-data-[platform=mac]:inline-flex">⌘</Kbd>
      <Kbd className="in-data-[platform=mac]:hidden">Ctrl</Kbd>
    </React.Fragment>
  )
}

export { PlatformModifier }
