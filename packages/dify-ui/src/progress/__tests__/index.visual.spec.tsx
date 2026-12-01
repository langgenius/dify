import * as React from 'react'
import { ProgressCircle } from '..'
import { describeVisual } from '../../internal/visual-test'

const COLORS = ['gray', 'white', 'blue', 'warning', 'error'] as const
const SIZES = ['small', 'medium', 'large'] as const
const PERCENTAGES = [0, 35, 75, 100] as const

describeVisual('progress', {
  'circle-matrix': {
    width: 'auto',
    padding: 12,
    comparatorOptions: {
      allowedMismatchedPixels: 4,
      allowedMismatchedPixelRatio: 0.0005,
    },
    render: () => (
      <div className="grid grid-cols-[auto_repeat(3,auto)] items-center gap-x-5 gap-y-3">
        <div />
        {SIZES.map((size) => (
          <div key={size} className="system-xs-medium text-text-tertiary">
            {size} (0 / 35 / 75 / 100%)
          </div>
        ))}

        {COLORS.map((color) => {
          const isWhite = color === 'white'
          return (
            <React.Fragment key={color}>
              <div className="system-xs-medium text-text-secondary">{color}</div>
              {SIZES.map((size) => (
                <div
                  key={`${color}-${size}`}
                  className={
                    isWhite
                      ? 'flex w-fit items-center gap-3 rounded-md bg-gray-900 px-2.5 py-1.5'
                      : 'flex items-center gap-3'
                  }
                >
                  {PERCENTAGES.map((percentage) => (
                    <ProgressCircle
                      key={`${color}-${size}-${percentage}`}
                      color={color}
                      size={size}
                      value={percentage}
                      aria-label={`${color} ${size} ${percentage}%`}
                    />
                  ))}
                </div>
              ))}
            </React.Fragment>
          )
        })}
      </div>
    ),
  },
})
