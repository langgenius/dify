import type { ToolParameter } from '../types'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'

type Settings = Record<string, unknown>
export type ToolProblem =
  | 'missing'
  | 'invalidDefault'
  | 'invalidOption'
  | 'noOptions'
  | 'unsupported'
  | 'pending'
  | 'knowledge'
  | 'audio'
  | 'unavailable'
  | 'loading'
  | 'retry'
  | 'duplicate'

export type ToolSettingIssue = {
  type: ToolProblem
  parameter?: string
  warning?: boolean
}

export function useToolIssueMessage() {
  const { t } = useTranslation(['tools'])
  return useCallback(
    (issue: ToolSettingIssue) => {
      const message = t(($) => $[`agentTool.${issue.type}`])
      return issue.parameter ? `${issue.parameter} · ${message}` : message
    },
    [t],
  )
}

function blank(value: unknown) {
  if (value == null) return true
  if (typeof value === 'string') return !value.trim()
  if (typeof value === 'object') return Object.keys(value).length === 0
  return false
}

function hasSelection(value: unknown, keys: string[]) {
  if (!value || typeof value !== 'object') return false
  return keys.every((key) => {
    const field = Reflect.get(value, key)
    return typeof field === 'string' && !!field.trim()
  })
}

export function isUnsupportedAgentSetting(p: ToolParameter) {
  return p.form === 'schema' || ['file', 'files', 'system-files', 'secret-input'].includes(p.type)
}

export function checkToolSettings(
  parameters: ToolParameter[],
  settings: Settings,
  options: { research?: boolean; audio?: boolean; allowFirstOption?: boolean } = {},
): ToolSettingIssue[] {
  const issues: ToolSettingIssue[] = []
  const effective: Settings = { ...settings }
  for (const p of parameters) effective[p.name] ??= p.default
  const visible = (item: Pick<ToolParameter, 'show_on'>) =>
    item.show_on?.every((condition) => effective[condition.variable] === condition.value) ?? true

  for (const p of parameters) {
    if (p.form === 'llm' || !visible(p) || (options.research && p.name === 'resource')) continue
    const value = effective[p.name]
    const add = (type: ToolProblem, warning = false) =>
      issues.push({ type, parameter: p.name, warning })
    if (isUnsupportedAgentSetting(p)) {
      if (p.required || !blank(settings[p.name])) add('unsupported')
      continue
    }
    if (p.type === 'select' || p.type === 'dynamic-select') {
      const choices =
        p.options
          ?.filter(visible)
          .map((option) => option.value)
          .filter((option) => option.trim()) ?? []
      if (!choices.length) {
        if (p.type === 'dynamic-select') add('pending', !p.required || !blank(value))
        else if (p.required || !blank(value))
          add(options.audio && p.name === 'model' ? 'audio' : 'noOptions')
        continue
      }
      if (value == null && options.allowFirstOption && p.type === 'select' && p.required) continue
      if (!blank(value)) {
        const selected =
          p.multiple && typeof value === 'string'
            ? value
                .split(',')
                .map((v) => v.trim())
                .filter(Boolean)
            : Array.isArray(value)
              ? value
              : [value]
        if (
          (!p.multiple && Array.isArray(value)) ||
          !selected.length ||
          selected.some((v) => typeof v !== 'string' || !choices.includes(v))
        )
          add(settings[p.name] == null ? 'invalidDefault' : 'invalidOption')
        continue
      }
    }
    if (blank(value)) {
      if (p.required) add('missing')
    } else if (
      (p.type === 'model-selector' && !hasSelection(value, ['provider', 'model', 'model_type'])) ||
      (p.type === 'app-selector' && !hasSelection(value, ['app_id']))
    ) {
      add('missing')
    }
  }
  return issues
}
