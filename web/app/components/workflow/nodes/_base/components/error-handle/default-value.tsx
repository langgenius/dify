import type { DefaultValueForm } from './types'
import { Input } from '@langgenius/dify-ui/input'
import { Switch } from '@langgenius/dify-ui/switch'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { VarType } from '@/app/components/workflow/types'

const isBooleanDefaultChecked = (value: unknown) => {
  try {
    return (typeof value === 'string' ? JSON.parse(value) : value) === true
  } catch {
    return false
  }
}

type DefaultValueProps = {
  forms: DefaultValueForm[]
  onFormChange: (form: DefaultValueForm) => void
}
const DefaultValue = ({ forms, onFormChange }: DefaultValueProps) => {
  const { t } = useTranslation(['common', 'workflow'])
  const id = useId()

  return (
    <div className="px-4 pt-2">
      <div className="mb-2 body-xs-regular text-text-tertiary">
        {t(($) => $['nodes.common.errorHandle.defaultValue.desc'], { ns: 'workflow' })}
        &nbsp;
      </div>
      <div className="space-y-1">
        {forms.map((form, index) => {
          const isNumber = form.type === VarType.number || form.type === VarType.integer
          const isInput = form.type === VarType.string || isNumber
          const isBoolean = form.type === VarType.boolean
          const inputId = `${id}-${index}`
          const labelId = `${inputId}-label`
          return (
            <div key={form.key} className="py-1">
              <div className="mb-1 flex items-center">
                {isInput ? (
                  <label htmlFor={inputId} className="me-1 system-sm-medium text-text-primary">
                    {form.key}
                  </label>
                ) : isBoolean ? (
                  <label
                    id={labelId}
                    htmlFor={inputId}
                    className="me-1 system-sm-medium text-text-primary"
                  >
                    {form.key}
                  </label>
                ) : (
                  <div className="me-1 system-sm-medium text-text-primary">{form.key}</div>
                )}
                <div className="system-xs-regular text-text-tertiary">{form.type}</div>
              </div>
              {isInput && (
                <Input
                  id={inputId}
                  type={isNumber ? 'number' : 'text'}
                  placeholder={t(($) => $['placeholder.input'], { ns: 'common' })}
                  value={form.value || (form.type === VarType.string ? '' : 0)}
                  onValueChange={(value) => onFormChange({ key: form.key, type: form.type, value })}
                />
              )}
              {isBoolean && (
                <Switch
                  id={inputId}
                  aria-labelledby={labelId}
                  checked={isBooleanDefaultChecked(form.value)}
                  onCheckedChange={(value) =>
                    onFormChange({ key: form.key, type: form.type, value })
                  }
                />
              )}
              {(form.type === VarType.array ||
                form.type === VarType.arrayBoolean ||
                form.type === VarType.arrayNumber ||
                form.type === VarType.arrayString ||
                form.type === VarType.arrayObject ||
                form.type === VarType.object) && (
                <CodeEditor
                  language={CodeLanguage.json}
                  value={form.value}
                  onChange={(value) => onFormChange({ key: form.key, type: form.type, value })}
                />
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default DefaultValue
