import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { UserActionButtonType } from '@/app/components/workflow/nodes/human-input/types'
import { InputVarType } from '@/app/components/workflow/types'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import {
  createHumanInputFormFixture,
  createWorkflowProcessFixture,
} from '@/test/fixtures/workflow-process'
import WorkflowBody from '../workflow-body'

const mockSubmit = vi.fn().mockResolvedValue(undefined)
const mockSwitchTab = vi.fn()
const form = createHumanInputFormFixture({
  form_content: 'Name: {{#$output.name#}}',
  inputs: [
    {
      type: InputVarType.paragraph,
      output_variable_name: 'name',
      default: { type: 'constant', value: '', selector: [] },
    },
  ],
  actions: [{ id: 'submit', title: 'Submit', button_style: UserActionButtonType.Primary }],
})

describe('WorkflowBody', () => {
  it('should render workflow information and allow click and keyboard tab switching', async () => {
    const user = userEvent.setup()
    function Scenario() {
      const [tab, setTab] = useState('RESULT')
      return (
        <WorkflowBody
          content="detail"
          currentTab={tab}
          depth={2}
          isError={false}
          onSubmitHumanInputForm={mockSubmit}
          onSwitchTab={setTab}
          showResultTabs
          siteInfo={{ title: 'Test app', show_workflow_steps: true }}
          taskId="task-1"
          workflowProcessData={createWorkflowProcessFixture({
            resultText: 'done',
          })}
        />
      )
    }
    render(<Scenario />)

    expect(screen.getByRole('button', { name: /workflowProcessSucceeded/ })).toBeInTheDocument()
    expect(screen.getByText('task-1-1')).toBeInTheDocument()
    expect(screen.getByRole('tablist')).toBeInTheDocument()

    const resultTab = screen.getByRole('tab', { name: /(?:^|\.)result(?=$|:)/ })
    const detailTab = screen.getByRole('tab', { name: /(?:^|\.)detail(?=$|:)/ })
    expect(resultTab).toHaveAttribute('aria-selected', 'true')
    expect(detailTab).toHaveAttribute('aria-selected', 'false')
    expect(screen.getByRole('tabpanel', { name: /(?:^|\.)result(?=$|:)/ })).toBeInTheDocument()
    expect(await screen.findByText('done')).toBeInTheDocument()

    await user.click(detailTab)

    expect(detailTab).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: /(?:^|\.)detail(?=$|:)/ })).toBeInTheDocument()
    const detailEditor = await screen.findByRole('textbox')
    expect(screen.queryByText('done')).not.toBeInTheDocument()
    expect(detailEditor).toHaveAttribute('readonly')
    expect(detailEditor).toHaveValue(JSON.stringify('detail', null, 2))

    await user.keyboard('{ArrowLeft}{Enter}')

    expect(resultTab).toHaveFocus()
    expect(resultTab).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: /(?:^|\.)result(?=$|:)/ })).toBeInTheDocument()
    expect(await screen.findByText('done')).toBeInTheDocument()
  })

  it('should omit tab roles when result tabs are hidden', async () => {
    render(
      <WorkflowBody
        content="detail"
        currentTab="DETAIL"
        depth={1}
        isError={false}
        onSubmitHumanInputForm={mockSubmit}
        onSwitchTab={mockSwitchTab}
        showResultTabs={false}
        siteInfo={null}
        workflowProcessData={createWorkflowProcessFixture()}
      />,
    )

    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByRole('tabpanel')).not.toBeInTheDocument()
    const detailEditor = await screen.findByRole('textbox')
    expect(detailEditor).toHaveAttribute('readonly')
    expect(detailEditor).toHaveValue(JSON.stringify('detail', null, 2))
  })

  it('should forward human input submissions', async () => {
    const user = userEvent.setup()
    render(
      <WorkflowBody
        content="detail"
        currentTab="RESULT"
        depth={1}
        isError={false}
        onSubmitHumanInputForm={mockSubmit}
        onSwitchTab={mockSwitchTab}
        showResultTabs
        siteInfo={null}
        workflowProcessData={createWorkflowProcessFixture({
          resultText: 'done',
          humanInputFormDataList: [form],
        })}
      />,
    )

    await user.type(screen.getByRole('textbox'), 'dify')
    await user.click(screen.getByRole('button', { name: 'Submit' }))

    expect(mockSubmit).toHaveBeenCalledWith('token-1', {
      action: 'submit',
      inputs: { name: 'dify' },
    })
  })
})
