import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWorkflowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { fullWorkflowAccessControl } from '@/app/components/workflow/hooks-store/store'
import ChatVariableTrigger from '../chat-variable-trigger'

describe('ChatVariableTrigger', () => {
  it('omits conversation variables from a workflow editor', () => {
    renderWorkflowComponent(<ChatVariableTrigger />, {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
    })
    expect(
      screen.queryByRole('button', { name: 'workflow.chatVariable.panelTitle' }),
    ).not.toBeInTheDocument()
  })

  function renderTrigger(canEdit: boolean) {
    const user = userEvent.setup()
    const { store } = renderWorkflowComponent(<ChatVariableTrigger />, {
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
      hooksStoreProps: { accessControl: { ...fullWorkflowAccessControl, canEdit } },
    })
    const button = screen.getByRole('button', { name: 'workflow.chatVariable.panelTitle' })
    return { user, store, button }
  }

  it('opens the chat variable panel when editing is allowed', async () => {
    const { user, store, button } = renderTrigger(true)
    expect(button).toBeEnabled()
    await user.click(button)
    expect(store.getState().showChatVariablePanel).toBe(true)
    expect(button).toHaveAttribute('aria-expanded', 'true')
  })

  it('keeps the chat variable panel closed when editing is disallowed', async () => {
    const { user, store, button } = renderTrigger(false)
    expect(button).toBeDisabled()
    await user.click(button)
    expect(store.getState().showChatVariablePanel).toBe(false)
    expect(button).toHaveAttribute('aria-expanded', 'false')
  })
})
