import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import WorkflowToolAction from '../workflow-tool-action'

it.each([
  { published: false, actionName: 'navigation.common.workflowAsTool' },
  { published: true, actionName: 'workflow.common.configure' },
])(
  'shows one accessible disabled reason when toolPublished=$published',
  async ({ published, actionName }) => {
    const reason = 'Publish the workflow before configuring the tool.'
    const screen = await render(
      <TooltipProvider delay={0}>
        <WorkflowToolAction
          disabled
          isLoading={false}
          message={reason}
          outdated={false}
          published={published}
          onConfigure={() => {}}
        />
      </TooltipProvider>,
    )
    const action = screen.getByRole('button', { name: actionName })
    await expect.element(action).toHaveAttribute('aria-disabled', 'true')
    await userEvent.tab()
    await expect.element(action).toHaveFocus()
    await expect.element(action).toHaveAccessibleDescription(reason)

    await action.hover()
    await expect.element(screen.getByText(reason, { exact: true })).toBeVisible()
    expect(screen.getByText(reason, { exact: true }).all()).toHaveLength(1)
    await expect.element(screen.getByRole('tooltip')).not.toBeInTheDocument()
  },
)
