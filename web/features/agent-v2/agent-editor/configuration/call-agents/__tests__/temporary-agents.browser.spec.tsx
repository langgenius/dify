import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import common from '@/i18n/locales/en-US/common.json'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { AgentCallAgents } from '..'

vi.unmock('react-i18next')

async function setup({
  initialValue,
  onSave,
}: {
  initialValue?: boolean
  onSave?: (enabled: boolean) => Promise<boolean>
} = {}) {
  onTestFinished(guardUnexpectedFetch())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, agentV2, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())

  function ConfigurePanel() {
    const [enabled, setEnabled] = useState(initialValue)

    async function save(enabled: boolean) {
      const saved = (await onSave?.(enabled)) ?? false
      if (saved) setEnabled(enabled)
      return saved
    }

    return (
      <AgentCallAgents
        agentId={TEST_AGENT_ID}
        candidates={[]}
        canReadReferences={false}
        allowTemporaryAgents={enabled}
        onSetAllowTemporaryAgents={onSave ? save : undefined}
      />
    )
  }

  await render(
    <QueryProvider>
      <I18nextProvider i18n={i18n}>
        <ConfigurePanel />
      </I18nextProvider>
    </QueryProvider>,
  )

  return page.getByRole('switch', { name: 'Create agents as needed', exact: true })
}

it('enables and disables temporary agents without saved Call agents and waits for saving', async () => {
  const save = createDeferred<boolean>()
  const onSave = vi
    .fn<(enabled: boolean) => Promise<boolean>>()
    .mockReturnValueOnce(save.promise)
    .mockResolvedValue(true)
  const setting = await setup({ onSave })

  await expect.element(page.getByText('No agents yet', { exact: true })).toBeVisible()
  await expect
    .element(page.getByText('Use Add agent, or type @ in Prompt.', { exact: true }))
    .toBeVisible()
  await expect.element(setting).not.toBeChecked()
  await setting.click()
  await expect.element(setting).toHaveAttribute('aria-busy', 'true')
  await expect.element(setting).toBeDisabled()
  await expect.element(setting).not.toBeChecked()
  expect(onSave).toHaveBeenCalledExactlyOnceWith(true)

  save.resolve(true)
  await expect.element(setting).toBeChecked()
  await expect.element(setting).toBeEnabled()
  await setting.click()
  await expect.element(setting).not.toBeChecked()
  expect(onSave.mock.calls).toEqual([[true], [false]])
})

it('keeps the saved setting when the change fails', async () => {
  const setting = await setup({ initialValue: true, onSave: async () => false })

  await setting.click()
  await expect.element(page.getByRole('alert')).toBeVisible()
  await expect.element(setting).toBeChecked()
  await expect.element(setting).toBeEnabled()
})

it('shows the saved setting disabled in read-only configuration', async () => {
  const setting = await setup({ initialValue: true })

  await expect.element(setting).toBeChecked()
  await expect.element(setting).toBeDisabled()
  await expect
    .element(page.getByText('The main agent can create agents for tasks during this run.'))
    .toBeVisible()
})
