'use client'

import type { FC } from 'react'
import type { ConfigurationAppMode } from '@/app/components/app/configuration/hooks/configuration-lifecycle/types'
import type { Inputs } from '@/models/debug'
import type { VisionFile, VisionSettings } from '@/types/app'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'
import { useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useContext } from 'use-context-selector'
import FeatureBar from '@/app/components/base/features/new-feature-panel/feature-bar'
import TextGenerationImageUploader from '@/app/components/base/image-uploader/text-generation-image-uploader'
import BoolInput from '@/app/components/workflow/nodes/_base/components/before-run-form/bool-input'
import ConfigContext from '@/context/debug-configuration'
import { ModelModeType } from '@/types/app'

export type IPromptValuePanelProps = {
  appType: ConfigurationAppMode
  onSend?: () => void
  inputs: Inputs
  visionConfig: VisionSettings
  onVisionFilesChange: (files: VisionFile[]) => void
}

function formatPromptInputValue(value: unknown): string {
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean')
    return String(value)
  return ''
}

const PromptValuePanel: FC<IPromptValuePanelProps> = ({
  appType,
  onSend,
  inputs,
  visionConfig,
  onVisionFilesChange,
}) => {
  const { t } = useTranslation(['appDebug', 'common', 'workflow'])
  const baseId = useId()
  const {
    readonly,
    canTestAndRun = false,
    onOpenFeatures,
    modelModeType,
    modelConfig,
    setInputs,
    mode,
    isAdvancedMode,
    completionPromptConfig,
    chatPromptConfig,
  } = useContext(ConfigContext)
  const debugInputReadonly = !canTestAndRun
  const [userInputFieldCollapse, setUserInputFieldCollapse] = useState(false)
  const promptVariables = modelConfig.configs.prompt_variables.filter(({ key, name }) => {
    return key && key?.trim() && name && name?.trim()
  })

  const promptVariableObj = useMemo(() => {
    const obj: Record<string, boolean> = {}
    promptVariables.forEach((input) => {
      obj[input.key] = true
    })
    return obj
  }, [promptVariables])

  // Initialize inputs with default values from promptVariables
  useEffect(() => {
    const newInputs = { ...inputs }
    let hasChanges = false

    promptVariables.forEach((variable) => {
      const { key, default: defaultValue } = variable
      // Only set default value if the field is empty and a default exists
      if (
        defaultValue !== undefined &&
        defaultValue !== null &&
        defaultValue !== '' &&
        (inputs[key] === undefined || inputs[key] === null || inputs[key] === '')
      ) {
        newInputs[key] = defaultValue
        hasChanges = true
      }
    })

    if (hasChanges) setInputs(newInputs)
  }, [promptVariables, inputs, setInputs])

  const canNotRun = useMemo(() => {
    if (mode !== 'completion') return true

    if (isAdvancedMode) {
      if (modelModeType === ModelModeType.chat)
        return chatPromptConfig?.prompt.every(({ text }) => !text)
      return !completionPromptConfig.prompt?.text
    } else {
      return !modelConfig.configs.prompt_template
    }
  }, [
    chatPromptConfig?.prompt,
    completionPromptConfig.prompt?.text,
    isAdvancedMode,
    mode,
    modelConfig.configs.prompt_template,
    modelModeType,
  ])

  const handleInputValueChange = (key: string, value: string | boolean) => {
    if (debugInputReadonly) return
    if (!(key in promptVariableObj)) return

    const newInputs = { ...inputs }
    promptVariables.forEach((input) => {
      if (input.key === key) newInputs[key] = value
    })
    setInputs(newInputs)
  }

  const onClear = () => {
    if (debugInputReadonly) return
    const newInputs: Inputs = {}
    promptVariables.forEach((item) => {
      newInputs[item.key] = ''
    })
    setInputs(newInputs)
  }

  return (
    <>
      <div className="relative z-1 mx-3 rounded-xl border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg shadow-md">
        <div className={cn('px-4 pt-3', userInputFieldCollapse ? 'pb-3' : 'pb-1')}>
          <button
            type="button"
            className="flex items-center gap-0.5 border-none bg-transparent px-0 py-0.5 text-start focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
            onClick={() => setUserInputFieldCollapse(!userInputFieldCollapse)}
          >
            <div className="system-md-semibold-uppercase text-text-secondary">
              {t(($) => $['inputs.userInputField'], { ns: 'appDebug' })}
            </div>
            {userInputFieldCollapse && (
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-s-line size-4 text-text-secondary"
              />
            )}
            {!userInputFieldCollapse && (
              <span
                aria-hidden="true"
                className="i-ri-arrow-down-s-line size-4 text-text-secondary"
              />
            )}
          </button>
          {!userInputFieldCollapse && (
            <div className="mt-1 system-xs-regular text-text-tertiary">
              {t(($) => $['inputs.completionVarTip'], { ns: 'appDebug' })}
            </div>
          )}
        </div>
        {!userInputFieldCollapse && promptVariables.length > 0 && (
          <div className="px-4 pt-3 pb-4">
            {promptVariables.map(({ key, name, type, options, max_length, required }) => (
              <div key={key} className="mb-4 last-of-type:mb-0">
                <div>
                  {type !== 'checkbox' && (
                    <div className="mb-1 flex h-6 items-center gap-1 system-sm-semibold text-text-secondary">
                      <div id={`${baseId}-${key}-label`} className="truncate">
                        {name || key}
                      </div>
                      {!required && (
                        <span className="system-xs-regular text-text-tertiary">
                          {t(($) => $['panel.optional'], { ns: 'workflow' })}
                        </span>
                      )}
                    </div>
                  )}
                  <div className="grow">
                    {type === 'string' && (
                      <Input
                        aria-labelledby={`${baseId}-${key}-label`}
                        value={inputs[key] ? formatPromptInputValue(inputs[key]) : ''}
                        onValueChange={(value) => handleInputValueChange(key, value)}
                        placeholder={name}
                        maxLength={max_length}
                        readOnly={debugInputReadonly}
                      />
                    )}
                    {type === 'paragraph' && (
                      <Textarea
                        aria-labelledby={`${baseId}-${key}-label`}
                        className="h-30 grow"
                        placeholder={name}
                        value={inputs[key] ? formatPromptInputValue(inputs[key]) : ''}
                        onValueChange={(value) => {
                          handleInputValueChange(key, value)
                        }}
                        readOnly={debugInputReadonly}
                      />
                    )}
                    {type === 'select' && (
                      <Select<string>
                        value={
                          typeof inputs[key] === 'string' && inputs[key] !== '' ? inputs[key] : null
                        }
                        disabled={debugInputReadonly}
                        onValueChange={(nextValue) => {
                          if (nextValue == null || nextValue === '') return
                          handleInputValueChange(key, nextValue)
                        }}
                      >
                        <SelectTrigger
                          aria-labelledby={`${baseId}-${key}-label`}
                          className="w-full"
                        >
                          <SelectValue
                            placeholder={t(($) => $['placeholder.select'], { ns: 'common' })}
                          />
                        </SelectTrigger>
                        <SelectContent>
                          {(options || []).map((option) => (
                            <SelectItem key={option} value={option}>
                              <SelectItemText>{option}</SelectItemText>
                              <SelectItemIndicator />
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                    {type === 'number' && (
                      <Input
                        aria-labelledby={`${baseId}-${key}-label`}
                        type="number"
                        value={
                          inputs[key] || inputs[key] === 0
                            ? formatPromptInputValue(inputs[key])
                            : ''
                        }
                        onValueChange={(value) => handleInputValueChange(key, value)}
                        placeholder={name}
                        maxLength={max_length}
                        readOnly={debugInputReadonly}
                      />
                    )}
                    {type === 'checkbox' && (
                      <BoolInput
                        name={name || key}
                        value={!!inputs[key]}
                        required={required}
                        onChange={(value) => {
                          handleInputValueChange(key, value)
                        }}
                        readonly={debugInputReadonly}
                      />
                    )}
                  </div>
                </div>
              </div>
            ))}
            {visionConfig?.enabled && (
              <div className="mt-3 justify-between xl:flex">
                <div className="me-1 w-30 shrink-0 py-2 text-sm text-text-primary">
                  {t(($) => $['imageUploader.imageUpload'], { ns: 'common' })}
                </div>
                <div className="grow">
                  <TextGenerationImageUploader
                    settings={visionConfig}
                    onFilesChange={(files) =>
                      onVisionFilesChange(
                        files
                          .filter((file) => file.progress !== -1)
                          .map((fileItem) => ({
                            type: 'image',
                            transfer_method: fileItem.type,
                            url: fileItem.url,
                            upload_file_id: fileItem.fileId,
                          })),
                      )
                    }
                    disabled={debugInputReadonly}
                  />
                </div>
              </div>
            )}
          </div>
        )}
        {!userInputFieldCollapse && (
          <div className="flex justify-between border-t border-divider-subtle p-4 pt-3">
            <Button className="w-18" disabled={debugInputReadonly} onClick={onClear}>
              {t(($) => $['operation.clear'], { ns: 'common' })}
            </Button>
            {canNotRun && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <Button
                      variant="primary"
                      disabled={canNotRun || !canTestAndRun}
                      onClick={() => onSend?.()}
                      className="w-24"
                    >
                      <span aria-hidden="true" className="i-ri-play-large-fill size-4 shrink-0" />
                      {t(($) => $['inputs.run'], { ns: 'appDebug' })}
                    </Button>
                  }
                />
                <TooltipContent>
                  {t(($) => $['otherError.promptNoBeEmpty'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!canNotRun && (
              <Button
                variant="primary"
                disabled={canNotRun || !canTestAndRun}
                onClick={() => onSend?.()}
                className="w-24"
              >
                <span aria-hidden="true" className="i-ri-play-large-fill size-4 shrink-0" />
                {t(($) => $['inputs.run'], { ns: 'appDebug' })}
              </Button>
            )}
          </div>
        )}
      </div>
      <div className="mx-3">
        <FeatureBar
          showFileUpload={false}
          isChatMode={appType !== 'completion'}
          onFeatureBarClick={onOpenFeatures}
          disabled={readonly}
          hideEditEntrance={readonly}
        />
      </div>
    </>
  )
}

export default React.memo(PromptValuePanel)
