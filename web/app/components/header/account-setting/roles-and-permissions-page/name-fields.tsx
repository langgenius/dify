import type { RoleUpsertRequest } from '@dify/contracts/api/console/workspaces/types.gen'
import type { InputProps } from '@langgenius/dify-ui/input'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { useTranslation } from 'react-i18next'

type NameFieldsValue = Required<Pick<RoleUpsertRequest, 'description' | 'name'>>

export function NameFields({
  value,
  onValueChange,
  nameLabel,
  namePlaceholder,
  descriptionPlaceholder,
  nameInputRef,
}: {
  value: NameFieldsValue
  onValueChange: (value: NameFieldsValue) => void
  nameLabel: string
  namePlaceholder: string
  descriptionPlaceholder: string
  nameInputRef?: InputProps['ref']
}) {
  const { t } = useTranslation(['permission'])

  return (
    <div className="grid items-start gap-3 sm:grid-cols-[2fr_3fr]">
      <Field
        name="name"
        validate={(name) => (String(name).trim() ? null : t(($) => $['fields.nameRequired']))}
      >
        <FieldLabel>{nameLabel}</FieldLabel>
        <Input
          value={value.name}
          onValueChange={(name) => onValueChange({ ...value, name })}
          placeholder={namePlaceholder}
          ref={nameInputRef}
          autoComplete="off"
        />
        <FieldError />
      </Field>
      <Field name="description">
        <FieldLabel>{t(($) => $['role.modal.descriptionLabel'])}</FieldLabel>
        <Input
          value={value.description}
          onValueChange={(description) => onValueChange({ ...value, description })}
          placeholder={descriptionPlaceholder}
          autoComplete="off"
        />
      </Field>
    </div>
  )
}
