import type { ChangeEvent } from 'react'
import type { EnvironmentVariable, EnvironmentVariableValue } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { isLLMEnvironmentVariableValue } from '@/app/components/workflow/llm-environment-variable'
import { LLMEnvironmentVariableValueField } from '@/app/components/workflow/llm-environment-variable-value-field'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { toast } from '@/app/notifications'
import { checkKeys, replaceSpaceWithUnderscoreInVarNameInput } from '@/utils/var'

type ModalPropsType = {
  env?: EnvironmentVariable
  onClose: () => void
  onSave: (env: EnvironmentVariable) => void
}

const getEnvInitialValue = (
  env: EnvironmentVariable | undefined,
  envSecrets: Record<string, string>,
): EnvironmentVariableValue | undefined => {
  if (!env) return undefined
  return env.value_type === 'secret' ? envSecrets[env.id] : env.value
}

const VariableModal = ({ env, onClose, onSave }: ModalPropsType) => {
  const secretLabelId = useId()

  const { t } = useTranslation(['appDebug', 'common', 'workflow', 'modelProvider'])
  const workflowStore = useWorkflowStore()
  const envSecrets = useStore((s) => s.envSecrets)
  const [type, setType] = useState<EnvironmentVariable['value_type']>(
    () => env?.value_type ?? 'string',
  )
  const [name, setName] = useState(() => env?.name ?? '')
  const [value, setValue] = useState<EnvironmentVariableValue | undefined>(() =>
    getEnvInitialValue(env, envSecrets),
  )
  const [description, setDescription] = useState<string>(() => env?.description ?? '')
  const [prevEnv, setPrevEnv] = useState(env)
  if (prevEnv !== env) {
    setPrevEnv(env)
    if (env) {
      setType(env.value_type)
      setName(env.name)
      setValue(getEnvInitialValue(env, envSecrets))
      setDescription(env.description)
    }
  }
  const originalLLMMode =
    env?.value_type === 'llm' && isLLMEnvironmentVariableValue(env.value)
      ? env.value.mode
      : undefined
  const isTypeChangeDisabled = (nextType: EnvironmentVariable['value_type']) =>
    !!env && (env.value_type === 'llm') !== (nextType === 'llm')

  const checkVariableName = (value: string) => {
    const { isValid, errorMessageKey } = checkKeys([value], false)
    if (!isValid) {
      toast.error(
        t(($) => $[`varKeyError.${errorMessageKey}`], {
          ns: 'appDebug',
          key: t(($) => $['env.modal.name'], { ns: 'workflow' }),
        }),
      )
      return false
    }
    return true
  }

  const handleVarNameChange = (e: ChangeEvent<HTMLInputElement>) => {
    replaceSpaceWithUnderscoreInVarNameInput(e.target)
    if (!!e.target.value && !checkVariableName(e.target.value)) return
    setName(e.target.value || '')
  }

  const handleTypeChange = (nextType: EnvironmentVariable['value_type']) => {
    if (isTypeChangeDisabled(nextType)) return
    setType(nextType)

    if (nextType === 'llm') {
      if (!isLLMEnvironmentVariableValue(value)) setValue(undefined)
      return
    }

    if (isLLMEnvironmentVariableValue(value)) {
      setValue('')
      return
    }

    if (nextType === 'number') {
      setValue(
        value === undefined || value === '' || !Number.isFinite(Number(value))
          ? undefined
          : Number(value),
      )
      return
    }

    if (typeof value === 'number') setValue(String(value))
  }

  const handleSave = () => {
    if (!checkVariableName(name)) return
    if (
      value === undefined ||
      value === '' ||
      (type === 'llm' && !isLLMEnvironmentVariableValue(value))
    )
      return toast.error(t(($) => $['env.modal.valueRequired'], { ns: 'workflow' }))

    // Add check for duplicate name when editing
    const envList = workflowStore.getState().environmentVariables
    if (env && env.name !== name && envList.some((e) => e.name === name))
      return toast.error(
        t(($) => $['varKeyError.keyAlreadyExists'], {
          ns: 'appDebug',
          key: t(($) => $['env.modal.name'], { ns: 'workflow' }),
        }),
      )
    // Original check for create new variable
    if (!env && envList.some((e) => e.name === name))
      return toast.error(
        t(($) => $['varKeyError.keyAlreadyExists'], {
          ns: 'appDebug',
          key: t(($) => $['env.modal.name'], { ns: 'workflow' }),
        }),
      )

    onSave({
      id: env ? env.id : uuid4(),
      value_type: type,
      name,
      value,
      description,
    })
    onClose()
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        handleSave()
      }}
      className={cn(
        'flex h-full w-90 flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-2xl',
      )}
    >
      <div className="mb-3 flex shrink-0 items-center justify-between p-4 pb-0 system-xl-semibold text-text-primary">
        {!env
          ? t(($) => $['env.modal.title'], { ns: 'workflow' })
          : t(($) => $['env.modal.editTitle'], { ns: 'workflow' })}
        <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} onClick={onClose}>
          <span aria-hidden className="i-ri-close-line size-4" />
        </IconButton>
      </div>
      <div className="px-4 py-2">
        {/* type */}
        <div className="mb-4">
          <div className="mb-1 flex h-6 items-center system-sm-semibold text-text-secondary">
            {t(($) => $['env.modal.type'], { ns: 'workflow' })}
          </div>
          <div
            role="group"
            aria-label={t(($) => $['env.modal.type'], { ns: 'workflow' })}
            className="grid grid-cols-4 gap-2"
          >
            <button
              type="button"
              aria-pressed={type === 'string'}
              disabled={isTypeChangeDisabled('string')}
              className={cn(
                'flex min-w-0 items-center justify-center rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg p-2 system-sm-regular text-text-secondary hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover hover:shadow-xs',
                type === 'string' &&
                  'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg system-sm-medium text-text-primary shadow-xs hover:border-components-option-card-option-selected-border',
              )}
              onClick={() => handleTypeChange('string')}
            >
              String
            </button>
            <button
              type="button"
              aria-pressed={type === 'number'}
              disabled={isTypeChangeDisabled('number')}
              className={cn(
                'flex min-w-0 items-center justify-center rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg p-2 system-sm-regular text-text-secondary hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover hover:shadow-xs',
                type === 'number' &&
                  'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg font-medium text-text-primary shadow-xs hover:border-components-option-card-option-selected-border',
              )}
              onClick={() => handleTypeChange('number')}
            >
              Number
            </button>
            <div className="relative min-w-0">
              <button
                id={secretLabelId}
                type="button"
                aria-pressed={type === 'secret'}
                disabled={isTypeChangeDisabled('secret')}
                className={cn(
                  'flex w-full min-w-0 items-center justify-center rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg p-2 pe-5 system-sm-regular text-text-secondary hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover hover:shadow-xs',
                  type === 'secret' &&
                    'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg font-medium text-text-primary shadow-xs hover:border-components-option-card-option-selected-border',
                )}
                onClick={() => handleTypeChange('secret')}
              >
                Secret
              </button>
              <Infotip>
                <InfotipTrigger
                  aria-labelledby={secretLabelId}
                  className="absolute inset-e-1 top-1/2 -translate-y-1/2"
                />
                <InfotipContent aria-labelledby={secretLabelId} className="w-60">
                  {t(($) => $['env.modal.secretTip'], { ns: 'workflow' })}
                </InfotipContent>
              </Infotip>
            </div>
            <button
              type="button"
              aria-pressed={type === 'llm'}
              disabled={isTypeChangeDisabled('llm')}
              className={cn(
                'flex min-w-0 items-center justify-center rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg p-2 system-sm-regular text-text-secondary hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover hover:shadow-xs',
                type === 'llm' &&
                  'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg font-medium text-text-primary shadow-xs hover:border-components-option-card-option-selected-border',
              )}
              onClick={() => handleTypeChange('llm')}
            >
              {t(($) => $['blocks.llm'], { ns: 'workflow' })}
            </button>
          </div>
        </div>
        {/* name */}
        <Field name="name" className="mb-4">
          <FieldLabel className="system-sm-semibold">
            {t(($) => $['env.modal.name'], { ns: 'workflow' })}
          </FieldLabel>
          <Input
            placeholder={t(($) => $['env.modal.namePlaceholder'], { ns: 'workflow' })}
            value={name}
            onChange={handleVarNameChange}
            onBlur={(e) => checkVariableName(e.target.value)}
            type="text"
          />
        </Field>
        {/* value */}
        <Field name="value" className="mb-4">
          {type === 'llm' ? (
            <div className="py-1 system-sm-semibold text-text-secondary">
              {t(($) => $['modelProvider.model'], { ns: 'modelProvider' })}
            </div>
          ) : (
            <FieldLabel className="system-sm-semibold">
              {t(($) => $['env.modal.value'], { ns: 'workflow' })}
            </FieldLabel>
          )}
          {type === 'llm' ? (
            <LLMEnvironmentVariableValueField
              value={isLLMEnvironmentVariableValue(value) ? value : undefined}
              requiredMode={originalLLMMode}
              popupClassName="w-[328px]! max-w-[328px]!"
              onChange={setValue}
            />
          ) : type !== 'number' ? (
            <Textarea
              className="h-20 p-2"
              value={typeof value === 'string' || typeof value === 'number' ? value : ''}
              placeholder={t(($) => $['env.modal.valuePlaceholder'], { ns: 'workflow' })}
              onValueChange={(value) => setValue(value)}
            />
          ) : (
            <NumberField
              step="any"
              value={typeof value === 'number' ? value : null}
              onValueChange={(value) => setValue(value ?? undefined)}
            >
              <NumberFieldGroup>
                <NumberFieldInput
                  placeholder={t(($) => $['env.modal.valuePlaceholder'], { ns: 'workflow' })}
                />
              </NumberFieldGroup>
            </NumberField>
          )}
        </Field>
        {/* description */}
        <Field name="description">
          <FieldLabel className="system-sm-semibold">
            {t(($) => $['env.modal.description'], { ns: 'workflow' })}
          </FieldLabel>
          <Textarea
            className="h-20 p-2"
            value={description}
            placeholder={t(($) => $['env.modal.descriptionPlaceholder'], { ns: 'workflow' })}
            onValueChange={(value) => setDescription(value)}
          />
        </Field>
      </div>
      <div className="flex flex-row-reverse rounded-b-2xl p-4 pt-2">
        <div className="flex gap-2">
          <Button onClick={onClose}>{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
          <Button variant="primary" type="submit">
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        </div>
      </div>
    </form>
  )
}

export default VariableModal
