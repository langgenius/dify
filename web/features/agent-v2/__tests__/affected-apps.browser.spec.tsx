import type { ComponentProps, ReactElement } from 'react'
import { AlertDialog, AlertDialogContent } from '@langgenius/dify-ui/alert-dialog'
import { createInstance } from 'i18next'
import { createRef } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { AgentPermission } from '@/features/agent-v2/acl'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import { createExternalAgentReferences } from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { render } from '@/test/render-with-router'
import { DeleteAgentForm } from '../delete-agent-form'
import { ExternalAgentConfirmationContent } from '../roster/components/external-agent-actions'

vi.unmock('react-i18next')

const agentId = '00000000-0000-4000-8000-000000000001'
const loadFailed = 'Could not confirm the affected apps.'
const uuid = (index: number) => `00000000-0000-4000-8000-${String(100 + index).padStart(12, '0')}`
const workflows = (count: number) =>
  Array.from({ length: count }, (_, index) => ({
    app_id: uuid(index),
    app_name: `Workflow ${index + 1}`,
  }))

type FakeHandlers = Parameters<typeof installFakeApi>[0]

async function renderDialog(ui: ReactElement, handlers: FakeHandlers) {
  await page.viewport(1024, 768)
  const fake = installFakeApi(handlers)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, app, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({ systemFeatures: {} })
  const screen = await render(
    <QueryProvider>
      <I18nextProvider i18n={i18n}>{ui}</I18nextProvider>
    </QueryProvider>,
  )
  onTestFinished(async () => {
    await screen.unmount()
    queryClient.clear()
    await fake()
  })
  const dialog = page.getByRole('alertdialog')
  await expect.element(dialog).toBeVisible()
  return {
    dialog,
    measure: () => {
      const { top, height } = dialog.element().getBoundingClientRect()
      return { top, height }
    },
  }
}

async function renderDeletion({
  count,
  hasSnapshot,
  fails = false,
}: {
  count: number
  hasSnapshot: boolean
  fails?: boolean
}) {
  const response = createDeferred<void>()
  const inputRef = createRef<HTMLInputElement>()
  const agent: ComponentProps<typeof DeleteAgentForm>['agent'] = {
    ...createAgentFixture({
      id: agentId,
      name: 'Research Agent',
      permission_keys: [AgentPermission.Delete, AgentPermission.Preview],
    }),
    published_references: hasSnapshot ? workflows(count) : undefined,
    agent_app_references: hasSnapshot ? [] : undefined,
  }
  const rendered = await renderDialog(
    <AlertDialog open>
      <AlertDialogContent initialFocus={inputRef}>
        <DeleteAgentForm agent={agent} inputRef={inputRef} isPending={false} onSubmit={() => {}} />
      </AlertDialogContent>
    </AlertDialog>,
    {
      console: {
        agent: {
          byAgentId: {
            referencingWorkflows: {
              get: async () => {
                await response.promise
                if (fails) throw apiError({ status: 503, message: 'Service unavailable' })
                return {
                  agent_app_references: [],
                  data: workflows(count).map((workflow) => ({
                    ...workflow,
                    app_mode: 'workflow',
                    workflow_id: agentId,
                    workflow_version: '1',
                  })),
                }
              },
            },
          },
        },
      },
    },
  )
  return { ...rendered, response }
}

describe('deleting an agent', () => {
  it('lists the apps the roster already has and only waits once the name is confirmed', async () => {
    const { dialog, measure, response } = await renderDeletion({ count: 3, hasSnapshot: true })
    await expect.element(dialog.getByRole('textbox')).toHaveFocus()
    await expect.element(dialog.getByRole('link', { name: 'Workflow 3' })).toBeVisible()
    const opened = measure()
    const confirm = dialog.getByRole('button', { name: 'Delete' })
    await expect.element(confirm).toBeDisabled()

    await dialog.getByRole('button', { name: 'Autofill' }).click()
    await expect.element(confirm).toHaveAttribute('aria-disabled', 'true')
    expect(measure()).toEqual(opened)

    response.resolve()
    await expect.element(confirm).toBeEnabled()
    expect(measure()).toEqual(opened)
  })

  it.each([
    { count: 0, settled: 'No apps using this agent are visible to you.' },
    { count: 1, settled: '1 app will no longer be able to call this agent' },
    { count: 8, settled: '8 apps will no longer be able to call this agent' },
  ])(
    'keeps its size when $count apps arrive after it opened without them',
    async ({ count, settled }) => {
      const { dialog, measure, response } = await renderDeletion({ count, hasSnapshot: false })
      await expect.element(dialog.getByRole('heading', { name: 'Used in apps' })).toBeVisible()
      expect(dialog.getByRole('link').elements()).toHaveLength(0)
      const opened = measure()

      response.resolve()
      await expect.element(dialog.getByText(settled)).toBeVisible()
      expect(measure()).toEqual(opened)
      await expect.element(dialog.getByRole('textbox')).toHaveFocus()
    },
  )

  it.each([
    { name: 'with a roster list', count: 3, hasSnapshot: true },
    { name: 'with an empty roster list', count: 0, hasSnapshot: true },
    { name: 'without a list', count: 3, hasSnapshot: false },
  ])('keeps its size when the check fails $name', async ({ count, hasSnapshot }) => {
    const { dialog, measure, response } = await renderDeletion({ count, hasSnapshot, fails: true })
    expect(dialog.getByRole('alert').elements()).toHaveLength(0)
    const opened = measure()

    response.resolve()
    await expect.element(dialog.getByRole('alert')).toMatchTextContent(loadFailed)
    expect(measure()).toEqual(opened)
    expect(dialog.getByRole('link').elements()).toHaveLength(hasSnapshot ? count : 0)
  })
})

describe.each([{ kind: 'delete' }, { kind: 'toggle' }] as const)(
  'external agent $kind',
  ({ kind }) => {
    it.each([{ count: 0 }, { count: 3 }])(
      'keeps its size when $count apps and the running-task warning arrive',
      async ({ count }) => {
        const response = createDeferred<void>()
        const { dialog, measure } = await renderDialog(
          <AlertDialog open>
            <ExternalAgentConfirmationContent
              request={{
                kind,
                agent: {
                  key: agentId,
                  name: 'Vendor Screening Agent',
                  role: '',
                  description: '',
                  enabled: true,
                  connectedByMe: true,
                  createdAt: 0,
                  updatedAt: 0,
                  referenceCount: count,
                  tags: [],
                  permissionKeys: [],
                },
                trigger: null,
                adjacentFocusTargets: [],
              }}
              pending={false}
              error={null}
              fallbackFocus={{ current: null }}
              onConfirm={() => {}}
              onPauseInstead={() => {}}
            />
          </AlertDialog>,
          {
            console: {
              externalAgents: {
                byAgentId: {
                  references: {
                    get: async () => {
                      await response.promise
                      return createExternalAgentReferences({
                        may_have_in_flight: true,
                        apps: workflows(count).map(({ app_id, app_name }) => ({
                          app_id,
                          name: app_name,
                          icon: null,
                          icon_background: null,
                          icon_type: null,
                          icon_url: null,
                          mode: 'workflow',
                          node_ids: [],
                        })),
                      })
                    },
                  },
                },
              },
            },
          },
        )
        await expect.element(dialog.getByRole('button', { name: 'Cancel' })).toHaveFocus()
        const warning = dialog.getByText('There may be tasks still in progress.')
        await expect.element(warning).not.toBeVisible()
        const opened = measure()

        response.resolve()
        await expect.element(warning).toBeVisible()
        expect(dialog.getByRole('link').elements()).toHaveLength(count)
        expect(measure()).toEqual(opened)
      },
    )
  },
)
