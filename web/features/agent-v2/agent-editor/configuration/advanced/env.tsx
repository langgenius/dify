'use client'

import type { SelectChangeEventDetails } from '@langgenius/dify-ui/select'
import type { EnvScope, EnvVariable } from '@/features/agent-v2/agent-composer/form-state'
import type { I18nKeysWithPrefix } from '@/types/i18n'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useAtomValue, useSetAtom } from 'jotai'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { toast } from '@/app/notifications'
import {
  addEnvVariableAtom,
  agentComposerEnvVariablesAtom,
  importEnvVariablesAtom,
  removeEnvVariableAtom,
  setEnvVariableKeyAtom,
  setEnvVariableScopeAtom,
  setEnvVariableValueAtom,
} from '@/features/agent-v2/agent-composer/store-modules/env'
import { ENABLE_AGENT_SECRET_ENV_VARIABLES } from '@/features/agent-v2/agent-editor/feature-flags'
import { checkKeys } from '@/utils/var'
import { ConfigureSection } from '../common/section'
import { AgentConfigureTipContent } from '../common/tip-content'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { getEnvImportPlatform, parseEnvImport } from './env-utils'

const scopeLabelKeys = {
  plain: 'agentDetail.configure.advancedSettings.envEditor.scopePlain',
  secret: 'agentDetail.configure.advancedSettings.envEditor.scopeSecret',
} as const satisfies Record<
  EnvScope,
  I18nKeysWithPrefix<'agentV2', 'agentDetail.configure.advancedSettings.envEditor.'>
>

const envScopeOptions: EnvScope[] = ['secret', 'plain']

const envImportTipKeys = {
  mac: 'agentDetail.configure.advancedSettings.envEditor.importEnvTip.mac',
  windows: 'agentDetail.configure.advancedSettings.envEditor.importEnvTip.windows',
  other: 'agentDetail.configure.advancedSettings.envEditor.importEnvTip.other',
} as const

const maskedEnvValue = '••••••••••••'

const getCurrentEnvImportPlatform = () => {
  if (typeof navigator === 'undefined') return 'other'

  const userAgentData = (navigator as Navigator & { userAgentData?: { platform?: string } })
    .userAgentData

  return getEnvImportPlatform({
    platform: userAgentData?.platform ?? navigator.platform,
    userAgent: navigator.userAgent,
  })
}

const createEnvVariable = (): EnvVariable => ({
  id: uuid4(),
  key: '',
  value: '',
  scope: 'plain',
})

const createEnvVariableFromEntry = ({
  key,
  value,
}: {
  key: string
  value: string
}): EnvVariable => ({
  ...createEnvVariable(),
  key,
  value,
})

function EnvEditorScope({
  editable,
  scope,
  onChange,
}: {
  editable?: boolean
  scope: EnvScope
  onChange?: (scope: EnvScope, eventDetails: SelectChangeEventDetails) => void
}) {
  const { t } = useTranslation(['agentV2'])

  if (!editable) {
    return (
      <span className="min-w-0 truncate px-3 system-xs-regular text-text-secondary">
        {t(($) => $[scopeLabelKeys[scope]])}
      </span>
    )
  }

  return (
    <Select<EnvScope>
      value={scope}
      onValueChange={(nextValue, eventDetails) => {
        if (!nextValue) return

        onChange?.(nextValue, eventDetails)
      }}
    >
      <SelectTrigger
        aria-label={t(($) => $['agentDetail.configure.advancedSettings.envEditor.scopeSelector'])}
        className="h-full max-w-none rounded-none bg-transparent px-3 py-0 system-xs-regular text-text-secondary hover:bg-state-base-hover focus-visible:bg-state-base-hover data-popup-open:bg-state-base-hover"
      >
        <SelectValue>{t(($) => $[scopeLabelKeys[scope]])}</SelectValue>
        <SelectIcon>
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-3.5" />
        </SelectIcon>
      </SelectTrigger>
      <SelectContent className="min-w-24">
        {envScopeOptions.map((option) => (
          <SelectItem<EnvScope> key={option} value={option} className="h-7 system-xs-regular">
            <SelectItemText>{t(($) => $[scopeLabelKeys[option]])}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function EnvEditorCell({
  children,
  className,
  header = false,
}: {
  children?: React.ReactNode
  className?: string
  header?: boolean
}) {
  const Cell = header ? 'th' : 'td'

  return (
    <Cell
      scope={header ? 'col' : undefined}
      className="h-7 min-w-0 border-e border-divider-subtle p-0 text-start align-middle font-normal last:border-e-0"
    >
      <div className={cn('flex h-full min-h-7 min-w-0 items-center', className)}>{children}</div>
    </Cell>
  )
}

function EnvEditorInput({
  'aria-label': ariaLabel,
  placeholder,
  shouldFocus,
  value,
  onValueChange,
}: {
  onValueChange?: (value: string) => void
  'aria-label': string
  placeholder: string
  shouldFocus?: boolean
  value: string
}) {
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (shouldFocus) inputRef.current?.focus()
  }, [shouldFocus])

  return (
    <input
      ref={inputRef}
      type="text"
      aria-label={ariaLabel}
      autoComplete="off"
      className="h-full w-full appearance-none border border-transparent bg-transparent px-3 py-0 system-xs-regular text-text-secondary caret-primary-600 outline-hidden -outline-offset-2 outline-state-accent-solid placeholder:text-components-input-text-placeholder hover:border-components-input-border-hover hover:bg-state-base-hover focus:border-transparent focus:bg-components-input-bg-active focus:outline-2 focus:outline-solid focus-visible:bg-state-base-hover"
      placeholder={placeholder}
      value={value}
      onChange={(event) => onValueChange?.(event.target.value)}
    />
  )
}

function EnvEditorRow({
  autoFocusField,
  variable,
  editable = false,
  isHighlighted,
  onDelete,
  onKeyChange,
  onScopeChange,
  onValueChange,
  showScope = true,
}: {
  autoFocusField?: 'key' | 'value'
  variable: EnvVariable
  editable?: boolean
  isHighlighted?: boolean
  onDelete: () => void
  onKeyChange?: (value: string) => void
  onScopeChange: (scope: EnvScope, eventDetails: SelectChangeEventDetails) => void
  onValueChange?: (value: string) => void
  showScope?: boolean
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const [isValueRevealed, setIsValueRevealed] = useState(false)
  const shouldMaskValue = variable.masked && !isValueRevealed
  const displayedValue = shouldMaskValue ? maskedEnvValue : variable.value
  const revealLabel = t(
    ($) =>
      $[
        isValueRevealed
          ? 'agentDetail.configure.advancedSettings.envEditor.hideValue'
          : 'agentDetail.configure.advancedSettings.envEditor.revealValue'
      ],
    { key: variable.key },
  )
  return (
    <tr
      className={cn(
        'border-t border-divider-subtle',
        isHighlighted && 'bg-background-default-hover',
      )}
    >
      <EnvEditorCell>
        {editable ? (
          <EnvEditorInput
            aria-label={t(($) => $['agentDetail.configure.advancedSettings.envEditor.keyColumn'])}
            placeholder={t(
              ($) => $['agentDetail.configure.advancedSettings.envEditor.keyPlaceholder'],
            )}
            shouldFocus={autoFocusField === 'key'}
            value={variable.key}
            onValueChange={onKeyChange}
          />
        ) : (
          <span
            className={cn(
              'min-w-0 truncate px-3 system-xs-regular text-text-secondary',
              isHighlighted && 'text-text-primary',
            )}
          >
            {variable.key}
          </span>
        )}
      </EnvEditorCell>
      <EnvEditorCell>
        {editable && !shouldMaskValue ? (
          <EnvEditorInput
            aria-label={t(($) => $['agentDetail.configure.advancedSettings.envEditor.valueColumn'])}
            placeholder={t(
              ($) => $['agentDetail.configure.advancedSettings.envEditor.valuePlaceholder'],
            )}
            shouldFocus={autoFocusField === 'value'}
            value={displayedValue}
            onValueChange={onValueChange}
          />
        ) : (
          <span className="min-w-0 truncate px-3 system-xs-regular text-text-secondary">
            {displayedValue}
          </span>
        )}
        {variable.masked && (
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  aria-label={revealLabel}
                  size="sm"
                  className="ms-auto me-2 shrink-0"
                  onClick={() => setIsValueRevealed((revealed) => !revealed)}
                >
                  <span
                    aria-hidden
                    className={cn(
                      isValueRevealed ? 'i-ri-eye-off-line' : 'i-ri-eye-line',
                      'size-4',
                    )}
                  />
                </IconButton>
              }
            />
            <TooltipContent>{revealLabel}</TooltipContent>
          </Tooltip>
        )}
      </EnvEditorCell>
      {showScope && (
        <EnvEditorCell>
          <EnvEditorScope editable={editable} scope={variable.scope} onChange={onScopeChange} />
        </EnvEditorCell>
      )}
      <EnvEditorCell className="justify-center">
        {editable && (
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  aria-label={t(
                    ($) => $['agentDetail.configure.advancedSettings.envEditor.deleteVariable'],
                    {
                      key:
                        variable.key ||
                        t(
                          ($) =>
                            $['agentDetail.configure.advancedSettings.envEditor.keyPlaceholder'],
                        ),
                    },
                  )}
                  tone="destructive"
                  onClick={onDelete}
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-4" />
                </IconButton>
              }
            />
            <TooltipContent>{tCommon(($) => $['operation.delete'])}</TooltipContent>
          </Tooltip>
        )}
      </EnvEditorCell>
    </tr>
  )
}

function EnvEditorDraftRow({
  onAdd,
  showScope = true,
}: {
  onAdd?: (options?: { focusField?: 'key' | 'value'; scope?: EnvScope }) => void
  showScope?: boolean
}) {
  const { t } = useTranslation(['agentV2'])
  const keyPlaceholder = t(
    ($) => $['agentDetail.configure.advancedSettings.envEditor.keyPlaceholder'],
  )
  const valuePlaceholder = t(
    ($) => $['agentDetail.configure.advancedSettings.envEditor.valuePlaceholder'],
  )
  const renderDraftPlaceholder = (label: string) => (
    <span className="min-w-0 truncate px-3 system-xs-regular text-components-input-text-placeholder">
      {label}
    </span>
  )

  const renderDraftValueCell = () => {
    if (!onAdd) return renderDraftPlaceholder(valuePlaceholder)

    return (
      <button
        type="button"
        aria-label={t(($) => $['agentDetail.configure.advancedSettings.envEditor.add'])}
        onClick={() => onAdd({ focusField: 'value' })}
        className="flex h-full w-full min-w-0 items-center px-3 text-start system-xs-regular text-components-input-text-placeholder hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        {valuePlaceholder}
      </button>
    )
  }

  return (
    <tr className="border-t border-divider-subtle">
      <EnvEditorCell>{renderDraftPlaceholder(keyPlaceholder)}</EnvEditorCell>
      <EnvEditorCell>{renderDraftValueCell()}</EnvEditorCell>
      {showScope && (
        <EnvEditorCell>
          <EnvEditorScope scope="plain" />
        </EnvEditorCell>
      )}
      <EnvEditorCell />
    </tr>
  )
}

export function EnvVariablesTable({
  editable = false,
  envVariables,
  focusedVariable,
  highlightedIndex,
  onAdd,
  onDelete,
  onKeyChange,
  onScopeChange,
  onValueChange,
  showDraftRow = true,
  showScope = true,
}: {
  editable?: boolean
  envVariables: EnvVariable[]
  focusedVariable?: { id: string; field: 'key' | 'value' }
  highlightedIndex?: number
  onAdd?: (options?: { focusField?: 'key' | 'value'; scope?: EnvScope }) => void
  onDelete: (id: string) => void
  onKeyChange?: (id: string, key: string) => void
  onScopeChange: (id: string, scope: EnvScope) => void
  onValueChange?: (id: string, value: string) => void
  showDraftRow?: boolean
  showScope?: boolean
}) {
  const { t } = useTranslation(['agentV2', 'appDebug'])
  const tableLabel = t(($) => $['agentDetail.configure.advancedSettings.envEditor.label'])
  const checkEnvVariableKey = (key: string) => {
    const { isValid, errorMessageKey } = checkKeys([key], false)
    if (!isValid) {
      toast.error(
        t(($) => $[`varKeyError.${errorMessageKey}`], {
          ns: 'appDebug',
          key: t(($) => $['agentDetail.configure.advancedSettings.envEditor.keyColumn']),
        }),
      )
      return false
    }

    return true
  }
  const handleKeyChange = (id: string, key: string) => {
    const normalizedKey = key.replaceAll(' ', '_')
    if (normalizedKey && !checkEnvVariableKey(normalizedKey)) return

    onKeyChange?.(id, normalizedKey)
  }

  return (
    <div className="@container overflow-hidden rounded-lg border border-divider-regular bg-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-3">
      <table className="w-full table-fixed border-collapse">
        <caption className="sr-only">{tableLabel}</caption>
        <colgroup>
          <col
            style={{
              width: showScope
                ? 'calc((100cqw - 100px) * 4 / 9)'
                : 'min(180px, calc(100cqw - 188px))',
            }}
          />
          <col />
          {showScope && <col className="w-18" />}
          <col className="w-7" />
        </colgroup>
        <thead>
          <tr className="text-text-tertiary">
            <EnvEditorCell header>
              <span className="px-3 system-xs-medium-uppercase">
                {t(($) => $['agentDetail.configure.advancedSettings.envEditor.keyColumn'])}
              </span>
            </EnvEditorCell>
            <EnvEditorCell header>
              <span className="px-3 system-xs-medium-uppercase">
                {t(($) => $['agentDetail.configure.advancedSettings.envEditor.valueColumn'])}
              </span>
            </EnvEditorCell>
            {showScope && (
              <EnvEditorCell header>
                <span className="px-3 system-xs-medium-uppercase">
                  {t(($) => $['agentDetail.configure.advancedSettings.envEditor.scopeColumn'])}
                </span>
              </EnvEditorCell>
            )}
            <EnvEditorCell header className="justify-center">
              {onAdd && (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <IconButton
                        aria-label={t(
                          ($) => $['agentDetail.configure.advancedSettings.envEditor.add'],
                        )}
                        onClick={() => onAdd()}
                      >
                        <span aria-hidden className="i-ri-add-line size-4" />
                      </IconButton>
                    }
                  />
                  <TooltipContent>
                    {t(($) => $['agentDetail.configure.advancedSettings.envEditor.add'])}
                  </TooltipContent>
                </Tooltip>
              )}
            </EnvEditorCell>
          </tr>
        </thead>
        <tbody>
          {envVariables.map((variable, index) => (
            <EnvEditorRow
              key={variable.id}
              autoFocusField={
                focusedVariable?.id === variable.id ? focusedVariable.field : undefined
              }
              variable={variable}
              editable={editable}
              isHighlighted={index === highlightedIndex}
              onDelete={() => onDelete(variable.id)}
              onKeyChange={(key) => handleKeyChange(variable.id, key)}
              onScopeChange={(scope) => onScopeChange(variable.id, scope)}
              onValueChange={(value) => onValueChange?.(variable.id, value)}
              showScope={showScope}
            />
          ))}
          {showDraftRow && <EnvEditorDraftRow onAdd={onAdd} showScope={showScope} />}
        </tbody>
      </table>
    </div>
  )
}

export function AgentEnvEditor() {
  const { t } = useTranslation(['agentV2'])
  const readOnly = useAgentOrchestrateReadOnly()
  const envVariables = useAtomValue(agentComposerEnvVariablesAtom)
  const addEnvVariable = useSetAtom(addEnvVariableAtom)
  const importEnvVariables = useSetAtom(importEnvVariablesAtom)
  const removeEnvVariable = useSetAtom(removeEnvVariableAtom)
  const setEnvVariableKey = useSetAtom(setEnvVariableKeyAtom)
  const setEnvVariableScope = useSetAtom(setEnvVariableScopeAtom)
  const setEnvVariableValue = useSetAtom(setEnvVariableValueAtom)
  const starterVariableRef = useRef<EnvVariable | undefined>(undefined)
  if (!starterVariableRef.current) starterVariableRef.current = createEnvVariable()
  const starterVariable = starterVariableRef.current
  const [focusedVariable, setFocusedVariable] = useState<{ id: string; field: 'key' | 'value' }>()
  const envImportInputRef = useRef<HTMLInputElement>(null)

  const envImportTip = t(($) => $[envImportTipKeys[getCurrentEnvImportPlatform()]])
  const envEditorTableId = 'agent-configure-env-editor-table'
  const visibleEnvVariables = envVariables.length > 0 ? envVariables : [starterVariable]

  const addVariable = ({
    focusField = 'key',
    scope,
  }: {
    focusField?: 'key' | 'value'
    scope?: EnvScope
  } = {}) => {
    const variable = {
      ...createEnvVariable(),
      ...(scope ? { scope } : {}),
    }

    addEnvVariable({
      starterVariable,
      variable,
    })
    setFocusedVariable({ id: variable.id, field: focusField })
  }
  const handleImportEnvVariables = async (file: File) => {
    const { invalidLineCount, variables } = parseEnvImport(await file.text())
    const importedVariables = variables.map(createEnvVariableFromEntry)

    if (invalidLineCount > 0) {
      toast.error(
        t(($) => $['agentDetail.configure.advancedSettings.envEditor.importSkippedInvalidLines'], {
          count: invalidLineCount,
        }),
      )
    }

    if (importedVariables.length === 0) return

    importEnvVariables(importedVariables)
  }
  const updateVariableKey = (id: string, key: string) => {
    setEnvVariableKey({ id, key, starterVariable })
  }
  const updateVariableScope = (id: string, scope: EnvScope) => {
    setEnvVariableScope({ id, scope, starterVariable })
  }
  const updateVariableValue = (id: string, value: string) => {
    setEnvVariableValue({ id, starterVariable, value })
  }
  const deleteVariable = (id: string) => {
    removeEnvVariable(id)
  }

  return (
    <ConfigureSection
      label={t(($) => $['agentDetail.configure.advancedSettings.envEditor.label'])}
      labelId="agent-configure-env-editor-label"
      headingLevel="h4"
      panelId={envEditorTableId}
      tip={<AgentConfigureTipContent type="env" />}
      headerClassName="gap-1 px-3"
      panelContentClassName="px-3"
      actions={
        !readOnly ? (
          <>
            <input
              ref={envImportInputRef}
              className="hidden"
              type="file"
              onChange={(event) => {
                const file = event.target.files?.[0]
                event.target.value = ''

                if (file) void handleImportEnvVariables(file)
              }}
            />
            <Tooltip>
              <TooltipTrigger
                render={
                  <button
                    type="button"
                    onClick={() => envImportInputRef.current?.click()}
                    className="flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 py-1 text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  >
                    <span aria-hidden className="i-ri-file-upload-line size-3.5" />
                    <span className="system-xs-medium">
                      {t(($) => $['agentDetail.configure.advancedSettings.envEditor.importEnv'])}
                    </span>
                  </button>
                }
              />
              <TooltipContent className="max-w-72">{envImportTip}</TooltipContent>
            </Tooltip>
          </>
        ) : undefined
      }
    >
      <EnvVariablesTable
        editable={!readOnly}
        envVariables={visibleEnvVariables}
        focusedVariable={focusedVariable}
        highlightedIndex={1}
        onAdd={readOnly ? undefined : addVariable}
        onDelete={deleteVariable}
        onKeyChange={updateVariableKey}
        onScopeChange={updateVariableScope}
        onValueChange={updateVariableValue}
        showDraftRow={false}
        showScope={ENABLE_AGENT_SECRET_ENV_VARIABLES}
      />
    </ConfigureSection>
  )
}
