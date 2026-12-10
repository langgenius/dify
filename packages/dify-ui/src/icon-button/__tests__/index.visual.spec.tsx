import * as React from 'react'
import { IconButton } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const ALL_VARIANTS = [
  'default',
  'primary',
  'secondary',
  'secondary-accent',
  'tertiary',
  'ghost',
  'ghost-accent',
] as const

const DESTRUCTIVE_VARIANTS = ['default', 'primary', 'secondary', 'tertiary', 'ghost'] as const

const SIZES = [
  { size: 'xs', iconClass: 'size-3.5' },
  { size: 'sm', iconClass: 'size-4' },
  { size: 'md', iconClass: 'size-4' },
  { size: 'lg', iconClass: 'size-4' },
  { size: 'xl', iconClass: 'size-5' },
] as const

function ColumnHeader({ children }: { children: React.ReactNode }) {
  return <div className="text-center system-xs-medium text-text-tertiary">{children}</div>
}

function RowHeader({ children }: { children: React.ReactNode }) {
  return <div className="system-xs-medium text-text-secondary">{children}</div>
}

describeVisual('icon-button', {
  variants: {
    width: 520,
    render: () => (
      <div className="grid grid-cols-[128px_repeat(6,minmax(0,1fr))] items-center gap-x-3 gap-y-3">
        <div />
        {SIZES.map(({ size }) => (
          <ColumnHeader key={size}>{size}</ColumnHeader>
        ))}
        <ColumnHeader>disabled</ColumnHeader>

        {ALL_VARIANTS.map((variant) => (
          <React.Fragment key={variant}>
            <RowHeader>{variant}</RowHeader>
            {SIZES.map(({ size, iconClass }) => (
              <div key={`${variant}-${size}`} className="flex justify-center">
                <IconButton variant={variant} size={size} aria-label={`${variant} ${size} info`}>
                  <span aria-hidden="true" className={`i-ri-information-2-line ${iconClass}`} />
                </IconButton>
              </div>
            ))}
            <div className="flex justify-center">
              <IconButton
                variant={variant}
                size="md"
                disabled
                aria-label={`${variant} disabled info`}
              >
                <span aria-hidden="true" className="i-ri-information-2-line size-4" />
              </IconButton>
            </div>
          </React.Fragment>
        ))}
      </div>
    ),
  },
  destructive: {
    width: 520,
    render: () => (
      <div className="grid grid-cols-[128px_repeat(6,minmax(0,1fr))] items-center gap-x-3 gap-y-3">
        <div />
        {SIZES.map(({ size }) => (
          <ColumnHeader key={size}>{size}</ColumnHeader>
        ))}
        <ColumnHeader>disabled</ColumnHeader>

        {DESTRUCTIVE_VARIANTS.map((variant) => (
          <React.Fragment key={variant}>
            <RowHeader>{variant}</RowHeader>
            {SIZES.map(({ size, iconClass }) => (
              <div key={`${variant}-${size}`} className="flex justify-center">
                <IconButton
                  variant={variant}
                  tone="destructive"
                  size={size}
                  aria-label={`${variant} destructive ${size} delete`}
                >
                  <span aria-hidden="true" className={`i-ri-delete-bin-line ${iconClass}`} />
                </IconButton>
              </div>
            ))}
            <div className="flex justify-center">
              <IconButton
                variant={variant}
                tone="destructive"
                size="md"
                disabled
                aria-label={`${variant} destructive disabled delete`}
              >
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
              </IconButton>
            </div>
          </React.Fragment>
        ))}
      </div>
    ),
  },
})
