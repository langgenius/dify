import * as React from 'react'
import { Button } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const ALL_VARIANTS = [
  'primary',
  'secondary',
  'secondary-accent',
  'tertiary',
  'ghost',
  'ghost-accent',
] as const

const DESTRUCTIVE_VARIANTS = ['primary', 'secondary', 'tertiary', 'ghost'] as const
const SIZES = ['small', 'medium', 'large'] as const

function ColumnHeader({ children }: { children: React.ReactNode }) {
  return <div className="system-xs-medium text-text-tertiary">{children}</div>
}

function RowHeader({ children }: { children: React.ReactNode }) {
  return <div className="system-xs-medium text-text-secondary">{children}</div>
}

describeVisual('button', {
  variants: {
    width: 800,
    render: () => (
      <div className="grid grid-cols-[120px_repeat(6,minmax(0,1fr))] items-center gap-x-4 gap-y-3">
        <div />
        {SIZES.map((size) => (
          <ColumnHeader key={size}>{size}</ColumnHeader>
        ))}
        <ColumnHeader>with icon</ColumnHeader>
        <ColumnHeader>disabled</ColumnHeader>
        <ColumnHeader>loading</ColumnHeader>

        {ALL_VARIANTS.map((variant) => (
          <React.Fragment key={variant}>
            <RowHeader>{variant}</RowHeader>
            {SIZES.map((size) => (
              <div key={`${variant}-${size}`}>
                <Button variant={variant} size={size}>
                  Action
                </Button>
              </div>
            ))}
            <div>
              <Button variant={variant}>
                <span aria-hidden="true" className="i-ri-rocket-line size-4" />
                Launch
              </Button>
            </div>
            <div>
              <Button variant={variant} disabled>
                Action
              </Button>
            </div>
            <div>
              <Button variant={variant} loading>
                Action
              </Button>
            </div>
          </React.Fragment>
        ))}
      </div>
    ),
  },
  destructive: {
    width: 680,
    render: () => (
      <div className="grid grid-cols-[100px_repeat(5,minmax(0,1fr))] items-center gap-x-3 gap-y-3">
        <div />
        {SIZES.map((size) => (
          <ColumnHeader key={size}>{size}</ColumnHeader>
        ))}
        <ColumnHeader>disabled</ColumnHeader>
        <ColumnHeader>loading</ColumnHeader>

        {DESTRUCTIVE_VARIANTS.map((variant) => (
          <React.Fragment key={variant}>
            <RowHeader>{variant}</RowHeader>
            {SIZES.map((size) => (
              <div key={`${variant}-${size}`}>
                <Button variant={variant} tone="destructive" size={size}>
                  Delete
                </Button>
              </div>
            ))}
            <div>
              <Button variant={variant} tone="destructive" disabled>
                Delete
              </Button>
            </div>
            <div>
              <Button variant={variant} tone="destructive" loading>
                Delete
              </Button>
            </div>
          </React.Fragment>
        ))}
      </div>
    ),
  },
})
