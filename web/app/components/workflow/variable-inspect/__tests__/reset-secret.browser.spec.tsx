import { createInstance } from 'i18next'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import common from '@/i18n/locales/en-US/common.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import workflowDebug from '@/i18n/locales/en-US/workflow-debug.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import { InspectVarsProvider } from '../../__tests__/inspect-vars-provider'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { BlockEnum } from '../../types'
import Panel from '../panel'

vi.unmock('react-i18next')

const variableId = 'd24c8ea4-d9e1-4e47-856e-5d1eaad7a482'
const refreshMessage = 'The variable type changed while you were editing. Refresh and try again.'
const notification = page.getByRole('region', { name: 'Notifications' }).getByRole('dialog')
const rejectEdit = () => {
  throw apiError({ status: 409, code: 'conflict', message: refreshMessage })
}
const rejectReset = () => {
  throw apiError({
    status: 409,
    code: 'secret_variable_reset_unsupported',
    message: 'Reset refused',
  })
}

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflows: {
          draft: {
            variables: { byVariableId: { patch: rejectEdit, reset: { put: rejectReset } } },
          },
        },
      },
    },
  },
})

async function openVariable(edited: boolean) {
  const i18n = createInstance().use(initReactI18next)
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { common, requestErrors, workflowDebug } },
  })
  const { queryClient } = createConsoleQueryWrapper({
    queryClient: createTestQueryClient(undefined, { caches: createErrorToastCaches() }),
    appDslVersion: '0.6.0',
  })
  await renderWorkflowBrowserComponent(
    <I18nextProvider i18n={i18n}>
      <InspectVarsProvider>
        <Panel />
      </InspectVarsProvider>
      <AppToaster timeout={0} />
    </I18nextProvider>,
    {
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
      queryClient,
      initialStoreState: {
        nodesWithInspectVars: [
          {
            nodeId: 'loop',
            nodeType: BlockEnum.Loop,
            nodePayload: { type: BlockEnum.Loop, title: 'Loop', desc: '' },
            title: 'Loop',
            isValueFetched: true,
            vars: [
              {
                id: variableId,
                type: 'node',
                name: 'credential',
                description: '',
                selector: ['loop', 'credential'],
                value_type: 'secret',
                value: 'temporary-debug-value',
                visible: true,
                edited,
                is_truncated: false,
              },
            ],
          },
        ],
      },
    },
  )

  await page.getByRole('button', { name: /credential/ }).click()
}

it('shows rerun guidance once and keeps the edited Secret when reset is refused', async () => {
  await openVariable(true)
  await page.getByRole('button', { name: 'Reset to last run value' }).click()

  await expect
    .element(notification)
    .toHaveAccessibleName(
      'This Secret variable cannot be restored to its last run value. Rerun the node that produced it to generate a new value.',
    )
  await expect.element(notification).toBeVisible()
  await expect.element(page.getByRole('textbox')).toHaveValue('temporary-debug-value')
  await expect.element(page.getByText('Edited')).toBeVisible()
})

it('shows the refresh message once and keeps the saved value when an edit conflicts', async () => {
  await openVariable(false)
  const value = page.getByRole('textbox')
  await value.fill('stale-edit')

  await expect.element(notification).toHaveAccessibleName(refreshMessage)
  await expect.element(notification).toBeVisible()
  await expect.element(value).toHaveValue('temporary-debug-value')
  await expect.element(page.getByText('Edited')).not.toBeInTheDocument()
})
