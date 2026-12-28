import type { ComponentProps } from 'react'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { IpPolicyDialogContent, IpPolicyForm } from '@/features/network-access/policy-editor'
import common from '@/i18n/locales/en-US/common.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'

vi.unmock('react-i18next')

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        networkAccessGroups: { currentIp: { get: async () => ({ client_ip: '203.0.113.42' }) } },
      },
    },
  },
}))

async function renderEditor(props: Partial<ComponentProps<typeof IpPolicyForm>> = {}) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper()
  const screen = await render(
    <ConsoleProvider>
      <I18nextProvider i18n={i18n}>
        <Dialog open disablePointerDismissal>
          <IpPolicyDialogContent>
            <IpPolicyForm mode="edit" initialName="Office" {...props} />
          </IpPolicyDialogContent>
        </Dialog>
      </I18nextProvider>
    </ConsoleProvider>,
  )
  return { screen, queryClient }
}

// Chromium loses native focus when the focused row is removed; happy-dom cannot prove recovery.
it.each([0, 1])(
  'keeps keyboard navigation at the adjacent input after removing row %i',
  async (index) => {
    const { screen, queryClient } = await renderEditor({
      initialEntries: ['10.0.0.0/8', '203.0.113.42'],
      currentIp: '192.0.2.1',
    })

    try {
      const inputs = screen.getByRole('textbox', { name: 'Allowlist', exact: true }).all()
      await inputs[index]!.click()
      await userEvent.tab()
      await expect
        .element(screen.getByRole('button', { name: 'Remove entry', exact: true }).nth(index))
        .toHaveFocus()
      await userEvent.keyboard('{Enter}')

      const remaining = screen.getByRole('textbox', { name: 'Allowlist', exact: true })
      await expect.element(remaining).toHaveValue(index === 0 ? '203.0.113.42' : '10.0.0.0/8')
      await expect.element(remaining).toHaveFocus()
      await userEvent.tab()
      await expect
        .element(screen.getByRole('button', { name: 'Remove entry', exact: true }))
        .toHaveFocus()
      expect(
        fake.console.workspaces.current.networkAccessGroups.currentIp.get,
      ).not.toHaveBeenCalled()
    } finally {
      await screen.unmount()
      queryClient.clear()
    }
  },
)

// The retry button previously unmounted while loading, and Add it could become natively disabled.
// Real Chromium verifies focus through both transitions, including an already allowed address.
async function withRetriedCurrentIp(
  initialValue: string,
  verifyAfterResolve: (context: {
    screen: Awaited<ReturnType<typeof renderEditor>>['screen']
    input: ReturnType<Awaited<ReturnType<typeof renderEditor>>['screen']['getByRole']>
    addCurrentIp: ReturnType<Awaited<ReturnType<typeof renderEditor>>['screen']['getByRole']>
  }) => Promise<void>,
) {
  const response = createDeferred<{ client_ip: string }>()
  const currentIp = fake.console.workspaces.current.networkAccessGroups.currentIp.get
  currentIp
    .mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'IP unavailable' }),
    )
    .mockReturnValueOnce(response.promise)
  const { screen, queryClient } = await renderEditor()

  try {
    const retry = screen.getByRole('button', { name: 'Retry', exact: true })
    await expect.element(retry).toBeVisible()
    const input = screen.getByRole('textbox', { name: 'Allowlist', exact: true })
    await input.fill(initialValue)
    await userEvent.tab()
    await expect
      .element(screen.getByRole('button', { name: 'Remove entry', exact: true }))
      .toHaveFocus()
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Add', exact: true })).toHaveFocus()
    await userEvent.tab()
    await expect.element(retry).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await expect.element(retry).toHaveAttribute('aria-disabled', 'true')
    await expect.element(retry).toHaveFocus()
    await expect.poll(() => currentIp.mock.calls.length).toBe(2)
    await userEvent.keyboard('{Enter}')
    expect(currentIp).toHaveBeenCalledTimes(2)

    response.resolve({ client_ip: '203.0.113.42' })
    const addCurrentIp = screen.getByRole('button', { name: 'Add it', exact: true })
    await expect.element(addCurrentIp).toHaveFocus()
    await expect.element(input).toHaveValue(initialValue)

    await verifyAfterResolve({ screen, input, addCurrentIp })

    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'Cancel', exact: true })).toHaveFocus()
    expect(currentIp).toHaveBeenCalledTimes(2)
  } finally {
    response.resolve({ client_ip: '203.0.113.42' })
    await screen.unmount()
    queryClient.clear()
  }
}

it('retains current-IP action focus through retry when the address is not yet allowed', async () => {
  await withRetriedCurrentIp('', async ({ input, addCurrentIp }) => {
    await expect.element(addCurrentIp).not.toHaveAttribute('aria-disabled', 'true')
    await userEvent.keyboard('{Enter}')
    await expect.element(input).toHaveValue('203.0.113.42')
    await expect.element(addCurrentIp).toHaveAttribute('aria-disabled', 'true')
    await expect.element(addCurrentIp).toHaveFocus()
  })
})

it('retains current-IP action focus through retry when the address is already allowed', async () => {
  await withRetriedCurrentIp('203.0.113.42', async ({ addCurrentIp }) => {
    await expect.element(addCurrentIp).toHaveAttribute('aria-disabled', 'true')
  })
})
