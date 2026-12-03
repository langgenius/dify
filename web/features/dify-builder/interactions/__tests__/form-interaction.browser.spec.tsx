import type { DifyBuilderActiveInteraction } from '../../types'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { DifyBuilderInteractionDock } from '../interaction-dock'

it('preserves decimal input while typing and submits numeric test data', async () => {
  const interaction: DifyBuilderActiveInteraction = {
    action_id: 'provide_testdata',
    card_seq: 0,
    valid_at_version: 1,
    card: {
      kind: 'form',
      seq: 0,
      at_version: 1,
      payload: {
        variant: 'testdata',
        fields: [
          { key: 'rate', label: 'Rate', type: 'number', required: true },
          { key: 'adjustment', label: 'Adjustment', type: 'number' },
          { key: 'limit', label: 'Limit', type: 'number' },
        ],
      },
    },
  }
  const submitInteraction = vi.fn(async () => true)
  const screen = await render(
    <WorkflowContext value={createWorkflowStore({})}>
      <DifyBuilderInteractionDock
        activeInteraction={interaction}
        busy={false}
        decision={null}
        interactionPending
        recheckReady={false}
        submitInteraction={submitInteraction}
      />
    </WorkflowContext>,
  )
  const rate = screen.getByRole('spinbutton', { name: 'Rate' })
  await rate.click()
  await userEvent.keyboard('1.05')
  await expect.element(rate).toHaveValue(1.05)

  const adjustment = screen.getByRole('spinbutton', { name: 'Adjustment' })
  await adjustment.click()
  await userEvent.keyboard('-0.05')
  await expect.element(adjustment).toHaveValue(-0.05)

  await screen.getByRole('button', { name: 'difyBuilder.runTest' }).click()
  expect(submitInteraction).toHaveBeenCalledWith(
    'provide_testdata',
    { mode: 'provide', inputs: { rate: 1.05, adjustment: -0.05 } },
    expect.any(Object),
  )
})
