import * as React from 'react'
import { Badge } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { StatusDot } from '../../status-dot'

const TONES = ['neutral', 'accent', 'success', 'warning', 'destructive'] as const
const SIZES = ['xs', 'sm', 'md'] as const

describeVisual('badge', {
  matrix: {
    width: 'auto',
    padding: 16,
    render: () => (
      <div className="flex flex-col gap-4">
        <div className="grid grid-cols-[auto_repeat(3,auto)] items-center gap-x-4 gap-y-2.5">
          <div />
          {SIZES.map((size) => (
            <div key={size} className="text-center system-xs-medium text-text-tertiary">
              {size}
            </div>
          ))}

          {TONES.map((tone) => (
            <React.Fragment key={tone}>
              <div className="system-xs-medium text-text-secondary">{tone}</div>
              {SIZES.map((size) => (
                <div key={`${tone}-${size}`} className="flex justify-center">
                  <Badge tone={tone} size={size}>
                    Beta
                  </Badge>
                </div>
              ))}
            </React.Fragment>
          ))}
        </div>

        <div className="flex items-center gap-4">
          <div className="system-xs-medium text-text-secondary">on-surface</div>
          <div className="flex items-center gap-3 rounded-lg bg-components-button-primary-bg px-3 py-2">
            {SIZES.map((size) => (
              <Badge key={`on-surface-${size}`} tone="on-surface" size={size}>
                21
              </Badge>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="system-xs-medium text-text-secondary">counts & composition</div>
          <Badge size="xs">3</Badge>
          <Badge size="sm">12</Badge>
          <Badge tone="accent">
            <span aria-hidden="true" className="i-dify-ui-ri-information-2-fill size-3 shrink-0" />
            Info
          </Badge>
          <span className="relative inline-flex">
            <Badge>0.4.2</Badge>
            <StatusDot status="error" size="small" className="absolute -inset-e-0.5 -top-0.5" />
          </span>
        </div>
      </div>
    ),
  },
})
