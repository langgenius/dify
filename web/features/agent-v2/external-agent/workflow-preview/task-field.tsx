import type { ComponentProps } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentTaskField } from '@/app/components/workflow/nodes/agent-v2/components/agent-task-field'
import { consoleQuery } from '@/service/console'
import {
  filterExternalAgentTaskVariables,
  isExternalAgentTaskVariableSupported,
  resolveExternalAgentTaskVariable,
} from './task-variables'

type SharedTaskFieldProps = ComponentProps<typeof AgentTaskField>

export function ExternalAgentTaskField({
  inputModes,
  ...props
}: Pick<
  SharedTaskFieldProps,
  | 'id'
  | 'readOnly'
  | 'value'
  | 'outputs'
  | 'onChange'
  | 'outputEditHandle'
  | 'onOutputTriggerDetach'
  | 'onOutputsChange'
> & { inputModes?: readonly string[] }) {
  const { t } = useTranslation(['agentRoster'])
  const { data: capabilities } = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions(),
  )
  const fileModes = capabilities?.input_file_modes
  const variableRules = useMemo<SharedTaskFieldProps['variableRules']>(() => {
    if (!inputModes || !fileModes) return undefined
    const supports = (variable: Parameters<typeof isExternalAgentTaskVariableSupported>[1]) =>
      isExternalAgentTaskVariableSupported(inputModes, variable, fileModes)
    return {
      selectableVariables(availableVars) {
        return filterExternalAgentTaskVariables(availableVars, supports)
      },
      canSelect(selector, availableVars) {
        const variable = resolveExternalAgentTaskVariable(selector, availableVars)
        return !!variable && supports(variable)
      },
      getWarning(selector, availableVars) {
        const variable = resolveExternalAgentTaskVariable(selector, availableVars)
        if (!variable || supports(variable)) return undefined
        return t(($) => $['external.workflow.task.unsupportedType'], {
          variable: selector.slice(1).join('.'),
          type: variable.type,
        })
      },
    }
  }, [inputModes, fileModes, t])

  return <AgentTaskField {...props} variant="external" variableRules={variableRules} />
}
