import type { Props as FormProps } from '../form'
import { useState } from 'react'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { BlockEnum, InputVarType, NodeRunningStatus } from '@/app/components/workflow/types'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import BeforeRunForm from '../index'

const selectorKey = '#producer.eligible#'

function AgentDebugForm({ onRun }: { onRun: (inputs: Record<string, unknown>) => void }) {
  const [values, setValues] = useState<FormProps['values']>({})
  const forms: FormProps[] = [
    {
      inputs: [
        {
          variable: selectorKey,
          label: { nodeType: BlockEnum.Code, nodeName: 'Check eligibility', variable: 'eligible' },
          type: InputVarType.checkbox,
          required: true,
        },
      ],
      values,
      onChange: setValues,
    },
  ]

  return (
    <BeforeRunForm
      nodeName="Agent"
      nodeType={BlockEnum.AgentV2}
      runningStatus={NodeRunningStatus.NotStart}
      forms={forms}
      filteredExistVarForms={forms}
      existVarValuesInForms={[{}]}
      onRun={onRun}
      onHide={() => {}}
      onStop={() => {}}
    />
  )
}

it('shows the upstream source and submits the selected boolean when debugging Agent V2', async () => {
  onTestFinished(guardUnexpectedFetch())
  const onRun = vi.fn()
  const screen = await renderWorkflowBrowserComponent(<AgentDebugForm onRun={onRun} />)
  const checkbox = screen.getByRole('checkbox', { name: /Check eligibility.*eligible/ })

  await expect.element(checkbox).not.toBeChecked()
  await checkbox.click()
  await expect.element(checkbox).toBeChecked()
  await screen.getByRole('button', { name: 'workflow.singleRun.startRun' }).click()

  expect(onRun).toHaveBeenCalledExactlyOnceWith({ [selectorKey]: true })
})
