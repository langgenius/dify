import type { AgentV2NodeType } from './types'
import type { Props as FormProps } from '@/app/components/workflow/nodes/_base/components/before-run-form/form'
import type { InputVar, ValueSelector } from '@/app/components/workflow/types'
import { InputVarType } from '@/app/components/workflow/types'
import { getAgentTaskSelectors, isAgentTaskOutput } from './task-variables'

// Enabled route conditions use Graphon's VariableTemplateParser and permit system variables.
const routeMarker = /\{\{#([\w-]{1,50}(?:\.[a-z_]\w{0,29}){1,10})#\}\}/gi

type Params = {
  payload: AgentV2NodeType
  getInputVarsFromSelectors: (selectors: ValueSelector[], useSourceMetadata: boolean) => InputVar[]
  runInputData: FormProps['values']
  setRunInputData: FormProps['onChange']
}

export default function getAgentV2SingleRunFormParams({
  payload,
  getInputVarsFromSelectors,
  runInputData,
  setRunInputData,
}: Params) {
  const selectors = getAgentTaskSelectors(payload.agent_task).filter(isAgentTaskOutput)

  if (payload.agent_output_routes?.enabled === true) {
    for (const { name } of payload.agent_output_routes.routes ?? []) {
      selectors.push(
        ...Array.from((name ?? '').matchAll(routeMarker), ([, path]) => path!.split('.')),
      )
    }
  }

  const inputs = getInputVarsFromSelectors(selectors, true)
  const forms: FormProps[] = inputs.length
    ? [{ inputs, values: runInputData, onChange: setRunInputData }]
    : []
  return {
    forms,
    getDependentVars: () => inputs.map((input) => input.variable.slice(1, -1).split('.')),
  }
}

export function getAgentV2SingleRunInputs(forms: FormProps[], values: Record<string, unknown>) {
  return Object.fromEntries(
    forms.flatMap(({ inputs }) =>
      inputs.map(({ variable, required, type }) => {
        const value = values[variable]
        if (value !== undefined || required) return [variable, value]
        return [variable, type === InputVarType.multiFiles ? [] : null]
      }),
    ),
  )
}
