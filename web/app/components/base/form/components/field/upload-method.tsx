import type { LabelProps } from '../label'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useCallback, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import { useFieldContext } from '../../form-context'

type UploadMethodFieldProps = {
  label: string
  labelOptions?: Omit<LabelProps, 'htmlFor' | 'label'>
  className?: string
}

const UploadMethodField = ({ label, labelOptions, className }: UploadMethodFieldProps) => {
  const labelId = useId()

  const { t } = useTranslation(['appDebug', 'common'])
  const field = useFieldContext<TransferMethod[]>()

  const { value } = field.state

  const handleUploadMethodChange = useCallback(
    (method: TransferMethod) => {
      field.handleChange(
        method === TransferMethod.all
          ? [TransferMethod.local_file, TransferMethod.remote_url]
          : [method],
      )
    },
    [field],
  )

  const selectedMethod = value.includes(TransferMethod.local_file)
    ? value.includes(TransferMethod.remote_url)
      ? TransferMethod.all
      : TransferMethod.local_file
    : value.includes(TransferMethod.remote_url)
      ? TransferMethod.remote_url
      : undefined
  const options = [
    {
      value: TransferMethod.local_file,
      label: t(($) => $['variableConfig.localUpload'], { ns: 'appDebug' }),
    },
    { value: TransferMethod.remote_url, label: 'URL' },
    { value: TransferMethod.all, label: t(($) => $['variableConfig.both'], { ns: 'appDebug' }) },
  ]

  return (
    <Field name={field.name} className={className}>
      <Fieldset
        className="flex flex-col items-stretch gap-y-0.5"
        render={
          <RadioGroup<TransferMethod>
            value={selectedMethod}
            onValueChange={handleUploadMethodChange}
          />
        }
      >
        <div className="flex h-6 items-center">
          <FieldsetLegend id={labelId} className={labelOptions?.className}>
            {label}
          </FieldsetLegend>
          {!labelOptions?.isRequired && labelOptions?.showOptional && (
            <span className="ms-1 system-xs-regular text-text-tertiary">
              {t(($) => $['label.optional'], { ns: 'common' })}
            </span>
          )}
          {labelOptions?.isRequired && (
            <span className="ms-1 system-xs-regular text-text-destructive-secondary">*</span>
          )}
          {labelOptions?.tooltip && (
            <Infotip>
              <InfotipTrigger aria-labelledby={labelId} className="ms-0.5" />
              <InfotipContent aria-labelledby={labelId} className="w-50">
                {labelOptions.tooltip}
              </InfotipContent>
            </Infotip>
          )}
        </div>
        <div className="grid grid-cols-3 gap-2">
          {options.map((option) => (
            <FieldItem key={option.value}>
              <FieldLabel className="block w-full min-w-0 py-0">
                <RadioItem<TransferMethod>
                  value={option.value}
                  className={cn(
                    'flex h-8 w-full cursor-default items-center justify-center rounded-md border border-components-option-card-option-border bg-components-option-card-option-bg px-2 system-sm-regular text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid data-checked:border-[1.5px] data-checked:border-components-option-card-option-selected-border data-checked:bg-components-option-card-option-selected-bg data-checked:shadow-xs',
                    'data-unchecked:cursor-pointer data-unchecked:hover:border-components-option-card-option-border-hover data-unchecked:hover:bg-components-option-card-option-bg-hover data-unchecked:hover:shadow-xs',
                  )}
                >
                  <span>{option.label}</span>
                </RadioItem>
              </FieldLabel>
            </FieldItem>
          ))}
        </div>
      </Fieldset>
    </Field>
  )
}

export default UploadMethodField
