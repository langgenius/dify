import { act, fireEvent, screen } from '@testing-library/react'
import { Suspense } from 'react'
import { ReactFlowProvider } from 'reactflow'
import common from '@/i18n/locales/en-US/common.json'
import difyBuilder from '@/i18n/locales/en-US/dify-builder.json'
import modelProvider from '@/i18n/locales/en-US/model-provider.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import workflowComments from '@/i18n/locales/en-US/workflow-comments.json'
import workflowGenerator from '@/i18n/locales/en-US/workflow-generator.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { I18nClientProvider } from '@/test/i18n-provider'
import { createNode } from '../../__tests__/fixtures'
import { renderWorkflowComponent } from '../../__tests__/workflow-test-env'
import { fullWorkflowAccessControl } from '../../hooks-store/store'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import PointAndTalk from '../index'
import './point-and-talk-api'

vi.unmock('react-i18next')

const mocks = vi.hoisted(() => ({
  loadResource:
    vi.fn<(locale: string, namespace: string) => Promise<{ default: Record<string, string> }>>(),
}))
vi.mock('@/i18n/load-resource', () => ({ loadI18nResource: mocks.loadResource }))

const baseResources = {
  'en-US': {
    common,
    workflow,
    workflowGenerator,
    modelProvider,
    requestErrors,
  },
}

function renderWithOuterSuspense() {
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  seedModelProviderQueries(queryClient)
  return renderWorkflowComponent(
    <I18nClientProvider locale="en-US" resource={baseResources}>
      <Suspense fallback={<span>Loading canvas</span>}>
        <ReactFlowProvider>
          <div style={{ width: 900, height: 650, position: 'relative' }}>
            <span>Canvas content</span>
            <WorkflowCanvas defaultNodes={nodes} />
            <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={vi.fn()} />
          </div>
        </ReactFlowProvider>
      </Suspense>
    </I18nClientProvider>,
    {
      queryClient,
      historyStore: { nodes, edges: [] },
      hooksStoreProps: {
        accessControl: fullWorkflowAccessControl,
        doSyncWorkflowDraft: async () => undefined,
      },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
    },
  )
}

function clickCanvasPicker() {
  const picker = screen.getByRole('button', { name: workflow['pointAndTalk.textHint'] })
  fireEvent.pointerDown(picker, {
    button: 0,
    isPrimary: true,
    pointerId: 1,
    clientX: 240,
    clientY: 180,
  })
  fireEvent.pointerUp(picker, {
    button: 0,
    isPrimary: true,
    pointerId: 1,
    clientX: 240,
    clientY: 180,
  })
}

describe('PointAndTalk i18n loading', () => {
  beforeEach(() => {
    mocks.loadResource.mockReset()
  })

  it('preloads Composer namespaces on mount and does not trigger outer Suspense on first click', async () => {
    const pendingDifyBuilder = createDeferred<{ default: Record<string, string> }>()
    const pendingComments = createDeferred<{ default: Record<string, string> }>()
    mocks.loadResource.mockImplementation((_locale, namespace) => {
      if (namespace === 'difyBuilder') return pendingDifyBuilder.promise
      if (namespace === 'workflowComments') return pendingComments.promise
      return Promise.resolve({ default: {} })
    })

    renderWithOuterSuspense()

    // Point and Talk renders immediately without waiting for Composer's extra namespaces.
    expect(
      await screen.findByRole('button', { name: workflow['pointAndTalk.textHint'] }),
    ).toBeVisible()
    expect(screen.getByText('Canvas content')).toBeVisible()
    expect(screen.queryByText('Loading canvas')).not.toBeInTheDocument()
    expect(mocks.loadResource).toHaveBeenCalledWith('en-US', 'workflowComments')
    expect(mocks.loadResource).toHaveBeenCalledWith('en-US', 'difyBuilder')

    // Even if the user clicks before the preloaded namespaces settle, the outer canvas stays visible.
    clickCanvasPicker()
    expect(screen.getByText('Canvas content')).toBeVisible()
    expect(screen.queryByText('Loading canvas')).not.toBeInTheDocument()

    await act(async () => {
      pendingComments.resolve({ default: workflowComments })
      pendingDifyBuilder.resolve({ default: difyBuilder })
      await Promise.all([pendingComments.promise, pendingDifyBuilder.promise])
    })

    expect(
      await screen.findByRole('textbox', {
        name: workflowGenerator['workflowGenerator.instruction'],
      }),
    ).toBeVisible()
    expect(screen.queryByText('Loading canvas')).not.toBeInTheDocument()
  })

  it('opens Composer synchronously on first click once preloaded namespaces have resolved', async () => {
    mocks.loadResource.mockImplementation(async (_locale, namespace) => {
      if (namespace === 'difyBuilder') return { default: difyBuilder }
      if (namespace === 'workflowComments') return { default: workflowComments }
      return { default: {} }
    })

    renderWithOuterSuspense()

    // Wait for Point and Talk to mount and its background preload to finish.
    expect(
      await screen.findByRole('button', { name: workflow['pointAndTalk.textHint'] }),
    ).toBeVisible()
    await act(async () => {
      await Promise.resolve()
    })

    clickCanvasPicker()

    expect(
      screen.getByRole('textbox', { name: workflowGenerator['workflowGenerator.instruction'] }),
    ).toBeVisible()
    expect(screen.queryByText('Loading canvas')).not.toBeInTheDocument()
  })
})
