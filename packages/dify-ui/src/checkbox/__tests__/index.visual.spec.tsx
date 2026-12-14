import * as React from 'react'
import { Checkbox, CheckboxSkeleton } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const INTERACTION_STATES = [
  { key: 'default', label: 'default', readOnly: false, disabled: false },
  { key: 'readonly', label: 'readOnly', readOnly: true, disabled: false },
  { key: 'disabled', label: 'disabled', readOnly: false, disabled: true },
] as const

const CHECK_STATES = [
  { key: 'unchecked', label: 'unchecked', checked: false, indeterminate: false },
  { key: 'checked', label: 'checked', checked: true, indeterminate: false },
  { key: 'indeterminate', label: 'indeterminate', checked: false, indeterminate: true },
] as const

describeVisual('checkbox', {
  matrix: {
    width: 440,
    render: () => (
      <div className="grid grid-cols-[88px_repeat(3,minmax(0,1fr))] items-center gap-x-4 gap-y-3">
        <div />
        {CHECK_STATES.map(({ key, label }) => (
          <div key={key} className="text-center system-xs-medium text-text-tertiary">
            {label}
          </div>
        ))}

        {INTERACTION_STATES.map(({ key: rowKey, label: rowLabel, readOnly, disabled }) => (
          <React.Fragment key={rowKey}>
            <div className="system-xs-medium text-text-secondary">{rowLabel}</div>
            {CHECK_STATES.map(({ key: colKey, checked, indeterminate }) => (
              <div key={`${rowKey}-${colKey}`} className="flex justify-center">
                <Checkbox
                  checked={checked}
                  indeterminate={indeterminate}
                  readOnly={readOnly}
                  disabled={disabled}
                  aria-label={`${rowLabel} ${colKey}`}
                />
              </div>
            ))}
          </React.Fragment>
        ))}

        <div className="system-xs-medium text-text-secondary">skeleton</div>
        <div className="flex justify-center">
          <CheckboxSkeleton aria-hidden="true" />
        </div>
      </div>
    ),
  },
})
