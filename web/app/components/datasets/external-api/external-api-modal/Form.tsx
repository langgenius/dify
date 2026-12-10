import type { SubmitEventHandler } from 'react'
import type { CreateExternalAPIReq, FormSchema } from '../declarations'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { SecretInput } from '@/app/components/base/secret-input'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'

type ExternalAPIFormProps = {
  id: string
  onSubmit: SubmitEventHandler<HTMLFormElement>
  className?: string
  itemClassName?: string
  fieldLabelClassName?: string
  value: CreateExternalAPIReq
  onChange: (val: CreateExternalAPIReq) => void
  formSchemas: FormSchema[]
  inputClassName?: string
  errors?: Partial<Record<'api_key' | 'endpoint' | 'name', string>>
}

type ExternalAPIFieldProps = {
  formSchema: FormSchema
  value: CreateExternalAPIReq
  onValueChange: (variable: string, value: string) => void
  itemClassName?: string
  fieldLabelClassName?: string
  inputClassName?: string
}

const ExternalAPIField = ({
  formSchema,
  value,
  onValueChange,
  itemClassName,
  fieldLabelClassName,
  inputClassName,
}: ExternalAPIFieldProps) => {
  const { t, i18n } = useTranslation(['common', 'dataset'])
  const docLink = useDocLink()
  const { variable, type, label, required } = formSchema
  const fieldValue =
    variable === 'name'
      ? value[variable]
      : value.settings[variable as keyof typeof value.settings] || ''

  const inputProps = {
    id: variable,
    placeholder: t(($) => $['placeholder.input'], { ns: 'common' }),
    value: fieldValue,
    onValueChange: (value: string) => onValueChange(variable, value),
    required,
    className: cn(inputClassName),
  }

  return (
    <Field name={variable} className={cn(itemClassName, 'self-stretch')}>
      <div className="flex w-full items-center justify-between">
        <label
          className={cn(fieldLabelClassName, 'system-sm-semibold text-text-secondary')}
          htmlFor={variable}
        >
          {label[i18n.language] || label.en_US}
          {required && <span className="ms-1 text-red-500">*</span>}
        </label>
        {variable === 'endpoint' && (
          <TextLink
            href={docLink('/use-dify/knowledge/external-knowledge-api') || '/'}
            target="_blank"
            className="body-xs-regular"
          >
            {t(($) => $.externalAPIPanelDocumentation, { ns: 'dataset' })}
          </TextLink>
        )}
      </div>
      {type === 'secret' ? (
        <SecretInput {...inputProps} />
      ) : (
        <Input
          {...inputProps}
          autoComplete="off"
          inputMode={variable === 'endpoint' ? 'url' : undefined}
          spellCheck={variable === 'endpoint' ? false : undefined}
        />
      )}
      <FieldError />
    </Field>
  )
}

const ExternalAPIForm = memo(
  ({
    id,
    onSubmit,
    className,
    itemClassName,
    fieldLabelClassName,
    value,
    onChange,
    formSchemas,
    inputClassName,
    errors,
  }: ExternalAPIFormProps) => {
    const handler = (variable: string, nextValue: string) => {
      if (variable === 'name') {
        onChange({ ...value, [variable]: nextValue })
      } else {
        onChange({
          ...value,
          settings: {
            ...value.settings,
            [variable]: nextValue,
          },
        })
      }
    }

    return (
      <Form
        id={id}
        errors={errors}
        onSubmit={onSubmit}
        className={cn('flex flex-col items-start justify-center gap-4 self-stretch', className)}
      >
        {formSchemas.map((formSchema) => (
          <ExternalAPIField
            key={formSchema.variable}
            formSchema={formSchema}
            value={value}
            onValueChange={handler}
            itemClassName={itemClassName}
            fieldLabelClassName={fieldLabelClassName}
            inputClassName={inputClassName}
          />
        ))}
      </Form>
    )
  },
)

ExternalAPIForm.displayName = 'ExternalAPIForm'

export default ExternalAPIForm
