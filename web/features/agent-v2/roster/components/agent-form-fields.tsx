import type { Ref } from 'react'
import type { AgentFormValues, AgentIconSelection } from './agent-form'
import type { AgentFaceId } from '@/app/components/base/agent-faces/faces'
import type { IconPickerValue } from '@/app/components/base/icon-picker'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'

type AgentFormFieldsProps = {
  defaultValues: AgentFormValues
  icon: AgentIconSelection
  iconAriaLabel: string
  usedFaceIds?: readonly AgentFaceId[]
  onIconChange: (value: IconPickerValue) => void
  ref: Ref<HTMLInputElement>
}

export function AgentFormFields({
  defaultValues,
  icon,
  iconAriaLabel,
  usedFaceIds,
  onIconChange,
  ref,
}: AgentFormFieldsProps) {
  const { t } = useTranslation(['agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const bodyRef = useRef<HTMLDivElement>(null)

  const readFormSeedText = () => {
    const form = bodyRef.current?.closest('form')
    if (!form) {
      return {
        name: defaultValues.name,
        role: defaultValues.role,
        description: defaultValues.description,
      }
    }
    const formData = new FormData(form)
    const readText = (key: string) => {
      const val = formData.get(key)
      return typeof val === 'string' ? val : ''
    }
    return {
      name: readText('name'),
      role: readText('role'),
      description: readText('description'),
    }
  }

  return (
    <DialogBody ref={bodyRef} className="space-y-5">
      <div className="flex items-start gap-4">
        <IconPicker value={icon} onValueChange={onIconChange}>
          <IconPickerTrigger size="3xl" shape="circle" aria-label={iconAriaLabel} />
          <IconPickerContent
            enableAgentFaces
            usedFaceIds={usedFaceIds}
            getSeedText={readFormSeedText}
          />
        </IconPicker>
        <div className="flex min-w-0 flex-1 flex-col items-start gap-3 pb-1 sm:flex-row">
          <Field
            name="name"
            className="min-w-0 flex-1"
            validate={(value) => {
              if (typeof value === 'string' && value.length > 0 && !value.trim())
                return t(($) => $['roster.createForm.nameRequired'], { ns: 'agentRoster' })

              return null
            }}
          >
            <FieldLabel>
              {t(($) => $['roster.createForm.nameLabel'], { ns: 'agentRoster' })}
            </FieldLabel>
            <Input
              ref={ref}
              autoComplete="off"
              defaultValue={defaultValues.name}
              maxLength={255}
              placeholder={t(($) => $['roster.createForm.namePlaceholder'], { ns: 'agentRoster' })}
              required
            />
            <FieldError match="valueMissing">
              {t(($) => $['roster.createForm.nameRequired'], { ns: 'agentRoster' })}
            </FieldError>
            <FieldError match="customError" />
          </Field>
          <Field name="role" className="min-w-0 flex-1">
            <FieldLabel>
              {t(($) => $['roster.createForm.roleLabel'], { ns: 'agentRoster' })}
              <span className="ms-1 system-xs-regular text-text-tertiary">
                {tCommon(($) => $['label.optional'])}
              </span>
            </FieldLabel>
            <Input
              autoComplete="off"
              defaultValue={defaultValues.role}
              maxLength={255}
              placeholder={t(($) => $['roster.createForm.rolePlaceholder'], { ns: 'agentRoster' })}
            />
          </Field>
        </div>
      </div>
      <Field name="description">
        <FieldLabel>
          {t(($) => $['roster.createForm.descriptionLabel'], { ns: 'agentRoster' })}
          <span className="ms-1 system-xs-regular text-text-tertiary">
            {tCommon(($) => $['label.optional'])}
          </span>
        </FieldLabel>
        <Textarea
          autoComplete="off"
          className="h-20 resize-none"
          defaultValue={defaultValues.description}
          maxLength={400}
          placeholder={t(($) => $['roster.createForm.descriptionPlaceholder'], {
            ns: 'agentRoster',
          })}
        />
      </Field>
    </DialogBody>
  )
}
