import * as React from 'react'
import { Switch, SwitchSkeleton } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const SIZES = ['xs', 'sm', 'md', 'lg'] as const

function ColumnHeader({ children }: { children: React.ReactNode }) {
  return <div className="system-xs-medium text-text-tertiary">{children}</div>
}

describeVisual('switch', {
  matrix: {
    width: 680,
    render: () => (
      <div className="grid grid-cols-[56px_repeat(4,minmax(0,1fr))_auto] items-center gap-x-4 gap-y-3">
        <div />
        <ColumnHeader>default</ColumnHeader>
        <ColumnHeader>readOnly</ColumnHeader>
        <ColumnHeader>disabled</ColumnHeader>
        <ColumnHeader>loading</ColumnHeader>
        <ColumnHeader>skeleton</ColumnHeader>

        {SIZES.map((size) => (
          <React.Fragment key={size}>
            <div className="system-xs-medium text-text-secondary">{size}</div>
            <div className="flex items-center gap-2">
              <Switch size={size} checked={false} aria-label={`${size} default unchecked`} />
              <Switch size={size} checked aria-label={`${size} default checked`} />
            </div>
            <div className="flex items-center gap-2">
              <Switch
                size={size}
                checked={false}
                readOnly
                aria-label={`${size} read-only unchecked`}
              />
              <Switch size={size} checked readOnly aria-label={`${size} read-only checked`} />
            </div>
            <div className="flex items-center gap-2">
              <Switch
                size={size}
                checked={false}
                disabled
                aria-label={`${size} disabled unchecked`}
              />
              <Switch size={size} checked disabled aria-label={`${size} disabled checked`} />
            </div>
            <div className="flex items-center gap-2">
              <Switch
                size={size}
                checked={false}
                loading
                aria-label={`${size} loading unchecked`}
              />
              <Switch size={size} checked loading aria-label={`${size} loading checked`} />
            </div>
            <div className="flex items-center">
              <SwitchSkeleton size={size} aria-hidden="true" />
            </div>
          </React.Fragment>
        ))}
      </div>
    ),
  },
})
