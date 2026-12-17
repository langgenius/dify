import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWorkflowComponent } from '../../__tests__/workflow-test-env'
import { fullWorkflowAccessControl } from '../../hooks-store/store'
import { BlockEnum } from '../../types'
import RunAndHistory from '../run-and-history'

vi.mock('../view-history', () => ({ default: () => null }))
vi.mock('../checklist', () => ({ default: () => null }))

it('uses supplied run access for both custom runs and previews', async () => {
  const user = userEvent.setup()
  const startPreview = vi.fn()
  const CustomRunMode = ({ text, disabled }: { text?: string; disabled?: boolean }) => (
    <button type="button" disabled={disabled}>
      {text}
    </button>
  )
  renderWorkflowComponent(
    <RunAndHistory
      showRunButton
      showPreviewButton
      runButtonText="Run"
      components={{ RunMode: CustomRunMode }}
    />,
    {
      hooksStoreProps: {
        handleWorkflowStartRunInChatflow: startPreview,
        accessControl: { ...fullWorkflowAccessControl, canRun: false },
      },
    },
  )
  expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled()
  const preview = screen.getByRole('button', { name: 'workflow.common.debugAndPreview' })
  expect(preview).toBeDisabled()
  await user.click(preview)
  expect(startPreview).not.toHaveBeenCalled()
})

it('passes denied run permission to a custom run control', async () => {
  const user = userEvent.setup()
  const startRun = vi.fn()
  const CustomRunMode = ({ text, disabled }: { text?: string; disabled?: boolean }) => (
    <button type="button" disabled={disabled} onClick={startRun}>
      {text}
    </button>
  )
  renderWorkflowComponent(
    <RunAndHistory
      showRunButton
      runButtonText="Test Run"
      components={{ RunMode: CustomRunMode }}
    />,
    {
      hooksStoreProps: { accessControl: { ...fullWorkflowAccessControl, canRun: false } },
    },
  )

  const run = screen.getByRole('button', { name: 'Test Run' })
  expect(run).toBeDisabled()
  await user.click(run)
  expect(startRun).not.toHaveBeenCalled()
})

it('keeps preview visible but prevents starting it when run permission is denied', async () => {
  const user = userEvent.setup()
  const startPreview = vi.fn()
  renderWorkflowComponent(<RunAndHistory showPreviewButton />, {
    hooksStoreProps: {
      accessControl: { ...fullWorkflowAccessControl, canRun: false },
      handleWorkflowStartRunInChatflow: startPreview,
    },
  })

  const preview = screen.getByRole('button', { name: 'workflow.common.debugAndPreview' })
  expect(preview).toBeDisabled()
  await user.click(preview)
  expect(startPreview).not.toHaveBeenCalled()
})

it('shows the checklist error when focusing a blocked Preview button', async () => {
  const user = userEvent.setup()
  const startPreview = vi.fn()
  renderWorkflowComponent(<RunAndHistory showPreviewButton />, {
    hooksStoreProps: { handleWorkflowStartRunInChatflow: startPreview },
    initialStoreState: {
      checklistItems: [
        {
          id: 'llm',
          type: BlockEnum.LLM,
          title: 'LLM',
          errorMessages: ['Select a model'],
          canNavigate: true,
        },
      ],
    },
  })

  const preview = screen.getByRole('button', { name: 'workflow.common.debugAndPreview' })
  expect(preview).toHaveAttribute('aria-disabled', 'true')
  await user.tab()
  expect(preview).toHaveFocus()
  expect(await screen.findByRole('tooltip')).toHaveTextContent('Select a model')
  await user.keyboard('{Enter}')
  expect(startPreview).not.toHaveBeenCalled()
})
