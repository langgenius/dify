import type { WorkflowAppLogPaginationResponse } from '@dify/contracts/api/console/apps/types.gen'
import { createInstance } from 'i18next'
import { Suspense } from 'react'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import { WorkflowRunTriggeredFrom } from '@/models/log'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import WorkflowAppLogList from '../list'

vi.unmock('react-i18next')

const TEST_RUN_ID = '019a0000-0000-7000-8000-000000000010'
const TEST_RUN_ID_2 = '019a0000-0000-7000-8000-000000000011'

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        traceRuns: {
          bySourceKind: {
            bySourceId: {
              get: ({ params }) => ({
                status: 'not_collected',
                source_kind: params.source_kind,
                source_id: params.source_id,
              }),
            },
          },
        },
        workflowRuns: {
          byRunId: {
            get: ({ params }) => ({
              id: params.run_id,
              version: '1.0.0',
              graph: { nodes: [], edges: [] },
              inputs: {},
              status: 'succeeded',
              outputs: { result: 'Workflow completed successfully' },
              error: null,
              elapsed_time: 1.25,
              total_tokens: 42,
              total_steps: 1,
              created_by_role: 'account',
              created_at: 1700000000,
              finished_at: 1700000002,
            }),
            nodeExecutions: {
              get: () => ({ data: [] }),
            },
          },
        },
      },
    },
  },
})

function readTokenColor(tokenClass: string, property: 'color' | 'backgroundColor') {
  const probe = document.createElement('div')
  probe.className = tokenClass
  document.body.append(probe)
  const value = getComputedStyle(probe)[property]
  probe.remove()
  return value
}

async function createDeferredRunLogI18n(runLogReady: Promise<typeof runLog>) {
  const i18n = createInstance()
  i18n.use(initReactI18next).use({
    type: 'backend' as const,
    read(
      _language: string,
      namespace: string,
      callback: (err: Error | null, data?: unknown) => void,
    ) {
      if (namespace === 'appLog') {
        callback(null, appLog)
        return
      }
      if (namespace === 'common') {
        callback(null, common)
        return
      }
      if (namespace === 'runLog') {
        void runLogReady.then(
          (bundle) => callback(null, bundle),
          (error: Error) => callback(error),
        )
        return
      }
      callback(null, {})
    },
  })

  await i18n.init({
    lng: 'en-US',
    ns: ['appLog', 'common'],
    defaultNS: 'appLog',
    keySeparator: false,
    interpolation: { escapeValue: false },
    react: { useSuspense: true },
  })
  return i18n
}

it('opens and animates the workflow log sheet immediately while the runLog translation bundle is still loading', async () => {
  await page.viewport(1280, 720)
  await emulateReducedMotion(false)

  const runLogBundle = createDeferred<typeof runLog>()
  const i18n = await createDeferredRunLogI18n(runLogBundle.promise)
  const { wrapper: Providers } = createConsoleQueryWrapper({ accountProfile: { timezone: 'UTC' } })
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/logs` })
  const onRefresh = vi.fn()

  const logs: WorkflowAppLogPaginationResponse = {
    page: 1,
    limit: 10,
    total: 2,
    has_more: false,
    data: [
      {
        id: 'log-1',
        created_at: 1700000000,
        workflow_run: {
          id: TEST_RUN_ID,
          status: 'succeeded',
          elapsed_time: 1.25,
          total_tokens: 42,
          triggered_from: WorkflowRunTriggeredFrom.APP_RUN,
        },
      },
      {
        id: 'log-2',
        created_at: 1700000060,
        workflow_run: {
          id: TEST_RUN_ID_2,
          status: 'succeeded',
          elapsed_time: 0.75,
          total_tokens: 18,
          triggered_from: WorkflowRunTriggeredFrom.APP_RUN,
        },
      },
    ],
  }

  const screen = await render(
    <NavigationProvider>
      <Providers>
        <I18nextProvider i18n={i18n}>
          <Suspense fallback={<div>outer-suspense-fallback</div>}>
            <WorkflowAppLogList
              logs={logs}
              appDetail={createAppDetailFixture({ id: TEST_APP_ID, mode: 'workflow' })}
              onRefresh={onRefresh}
            />
          </Suspense>
        </I18nextProvider>
      </Providers>
    </NavigationProvider>,
  )

  const activeBg = readTokenColor('bg-background-default-hover', 'backgroundColor')
  const firstRow = screen.getByRole('row', { name: /11\/14\/2023 10:13:20 PM/ })
  const secondRow = screen.getByRole('row', { name: /11\/14\/2023 10:14:20 PM/ })
  const firstTrigger = firstRow.getByRole('button', { name: '11/14/2023 10:13:20 PM' })
  await expect.element(firstTrigger).toBeVisible()
  const firstRowElement = firstRow.element()
  const secondRowElement = secondRow.element()
  const restBg = getComputedStyle(secondRowElement).backgroundColor

  const startedTransitions: string[] = []
  const onTransitionRun = (event: TransitionEvent) => {
    if (event.target instanceof HTMLElement && event.target.getAttribute('role') === 'dialog')
      startedTransitions.push(event.propertyName)
  }
  document.addEventListener('transitionrun', onTransitionRun)
  onTestFinished(() => document.removeEventListener('transitionrun', onTransitionRun))

  await userEvent.tab()
  await expect.element(firstTrigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  // Sheet mounts and starts its entry transition before runLog resolves, without suspending the page.
  const dialog = screen.getByRole('dialog', { name: appLog['runDetail.workflowTitle'] })
  await expect.element(dialog).toBeVisible()
  await expect.element(screen.getByText('outer-suspense-fallback')).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: common['operation.close'] }))
    .toHaveFocus()
  await expect.poll(() => startedTransitions).toContain('translate')
  expect(getComputedStyle(firstRowElement).backgroundColor).toBe(activeBg)
  expect(getComputedStyle(secondRowElement).backgroundColor).toBe(restBg)

  // Resolving runLog populates the Run tabs inside the already-mounted sheet.
  runLogBundle.resolve(runLog)
  await expect.element(dialog.getByRole('tab', { name: runLog.tracing })).toBeVisible()

  // The tabs render before the run detail and node execution requests finish.
  await expect
    .element(
      dialog
        .getByRole('tabpanel', { name: runLog.result })
        .getByText('Workflow completed successfully'),
    )
    .toBeVisible()

  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(firstTrigger).toHaveFocus()
  expect(getComputedStyle(firstRowElement).backgroundColor).toBe(restBg)
  expect(getComputedStyle(firstRowElement).outlineStyle).toBe('solid')
  expect(getComputedStyle(firstTrigger.element()).outlineStyle).toBe('none')
  expect(onRefresh).toHaveBeenCalledTimes(1)
})
