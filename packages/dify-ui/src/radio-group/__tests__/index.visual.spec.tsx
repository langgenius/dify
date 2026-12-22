import { Radio, RadioControl, RadioGroup, RadioItem, RadioSkeleton } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { Field, FieldItem, FieldLabel } from '../../field'
import { Fieldset, FieldsetLegend } from '../../fieldset'

describeVisual('radio-group', {
  matrix: {
    width: 560,
    render: () => (
      <div className="flex flex-col gap-5">
        <div className="grid grid-cols-3 gap-4">
          <Field name="defaultRadioStates">
            <Fieldset
              render={<RadioGroup defaultValue="selected" className="flex-col items-start gap-2" />}
            >
              <FieldsetLegend className="mb-1 py-1 system-xs-medium text-text-tertiary">
                Default
              </FieldsetLegend>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-secondary">
                  <Radio value="selected" />
                  Selected
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-secondary">
                  <Radio value="unselected" />
                  Unselected
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-disabled">
                  <Radio value="disabled" disabled />
                  Disabled
                </FieldLabel>
              </FieldItem>
            </Fieldset>
          </Field>

          <Field name="readOnlyRadioStates">
            <Fieldset
              render={
                <RadioGroup
                  defaultValue="ro-selected"
                  readOnly
                  className="flex-col items-start gap-2"
                />
              }
            >
              <FieldsetLegend className="mb-1 py-1 system-xs-medium text-text-tertiary">
                Read-only
              </FieldsetLegend>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-secondary">
                  <Radio value="ro-selected" />
                  Selected
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-secondary">
                  <Radio value="ro-unselected" />
                  Unselected
                </FieldLabel>
              </FieldItem>
            </Fieldset>
          </Field>

          <Field name="disabledRadioStates">
            <Fieldset
              render={
                <RadioGroup
                  defaultValue="dis-selected"
                  disabled
                  className="flex-col items-start gap-2"
                />
              }
            >
              <FieldsetLegend className="mb-1 py-1 system-xs-medium text-text-tertiary">
                Disabled group
              </FieldsetLegend>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-disabled">
                  <Radio value="dis-selected" />
                  Selected
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2 py-0 system-sm-regular text-text-disabled">
                  <Radio value="dis-unselected" />
                  Unselected
                </FieldLabel>
              </FieldItem>
              <div className="flex items-center gap-2 system-sm-regular text-text-tertiary">
                <RadioSkeleton aria-hidden="true" />
                Skeleton
              </div>
            </Fieldset>
          </Field>
        </div>

        <Field name="radioItemCards">
          <Fieldset
            render={
              <RadioGroup
                defaultValue="selected"
                className="grid grid-cols-3 items-stretch gap-3"
              />
            }
          >
            <FieldsetLegend className="col-span-full mb-1 py-1 system-xs-medium text-text-tertiary">
              RadioItem option cards
            </FieldsetLegend>
            {[
              {
                value: 'selected',
                title: 'Selected',
                description: 'Active choice',
                disabled: false,
              },
              {
                value: 'unselected',
                title: 'Unselected',
                description: 'Available option',
                disabled: false,
              },
              {
                value: 'disabled',
                title: 'Disabled',
                description: 'Unavailable',
                disabled: true,
              },
            ].map((item) => (
              <FieldItem key={item.value}>
                <RadioItem
                  value={item.value}
                  disabled={item.disabled}
                  nativeButton
                  render={<button type="button" />}
                  className="flex items-start justify-between gap-2 rounded-xl border border-components-option-card-option-border bg-components-option-card-option-bg p-3 text-start data-checked:border-components-option-card-option-selected-border data-checked:bg-components-option-card-option-selected-bg data-disabled:cursor-not-allowed data-disabled:opacity-50"
                >
                  <div>
                    <div className="system-sm-semibold text-text-primary">{item.title}</div>
                    <div className="mt-0.5 system-xs-regular text-text-tertiary">
                      {item.description}
                    </div>
                  </div>
                  <RadioControl aria-hidden="true" />
                </RadioItem>
              </FieldItem>
            ))}
          </Fieldset>
        </Field>
      </div>
    ),
  },
})
