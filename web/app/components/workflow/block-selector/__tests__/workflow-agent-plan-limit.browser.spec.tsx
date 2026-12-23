import { page, userEvent } from 'vite-plus/test/browser'
import { difyAgent, mocks, setup } from './workflow-agent-selector-browser-fixture'

// boundary: restore real translations so the provider supplies the plan limit message.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

// spec: agent-v2-workflow-execution/pick-a-roster-agent-disabled-by-plan-limits
it('keeps a configured, disabled Roster Agent visible and explains why it cannot be selected', async () => {
  mocks.fetchAgents.mockResolvedValue({
    data: [{ ...difyAgent, status: 'disabled' }],
    has_more: false,
    limit: 8,
    page: 1,
    total: 1,
  })
  const { picker, onSelect } = await setup()
  await picker.getByRole('tab', { name: 'Dify', exact: true }).click()
  const option = picker.getByRole('button', { name: /Research Agent/ })
  await expect.element(option).toBeVisible()
  await expect.element(option).toBeDisabled()
  await expect
    .element(option)
    .toHaveAccessibleDescription(
      'This node is unavailable due to plan limits. Upgrade your plan to restore access.',
    )
  await userEvent.tab()
  await expect.element(picker.getByRole('tabpanel', { name: 'Dify' })).toHaveFocus()
  await userEvent.tab()
  await expect.element(option).toHaveFocus()
  await expect
    .element(page.getByRole('tooltip'))
    .toHaveTextContent(
      'This node is unavailable due to plan limits. Upgrade your plan to restore access.',
    )
  await userEvent.keyboard('{Enter}')
  await expect.element(picker).toBeVisible()
  expect(onSelect).not.toHaveBeenCalled()
})
