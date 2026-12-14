import * as React from 'react'
import { StatusDot, StatusDotSkeleton } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const STATUSES = ['success', 'warning', 'error', 'normal', 'disabled'] as const
const SIZES = ['small', 'medium'] as const

describeVisual('status-dot', {
  matrix: {
    width: 'auto',
    padding: 12,
    comparatorOptions: {
      allowedMismatchedPixels: 4,
      allowedMismatchedPixelRatio: 0.0005,
    },
    render: () => (
      <div className="grid grid-cols-[auto_repeat(2,auto)] items-center gap-x-4 gap-y-3">
        <div />
        {SIZES.map((size) => (
          <div key={size} className="text-center system-xs-medium text-text-tertiary">
            {size}
          </div>
        ))}

        {STATUSES.map((status) => (
          <React.Fragment key={status}>
            <div className="system-xs-medium text-text-secondary">{status}</div>
            {SIZES.map((size) => (
              <div key={`${status}-${size}`} className="flex justify-center">
                <StatusDot status={status} size={size} />
              </div>
            ))}
          </React.Fragment>
        ))}

        <div className="system-xs-medium text-text-secondary">skeleton</div>
        {SIZES.map((size) => (
          <div key={`skeleton-${size}`} className="flex justify-center">
            <StatusDotSkeleton size={size} />
          </div>
        ))}
      </div>
    ),
  },
})
