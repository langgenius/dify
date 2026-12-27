import type { AnnotationReplyConfig } from '@/models/debug'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { createFeaturesStore, FeaturesContext } from '@/app/components/base/features/store'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import {
  createCatalogModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderHookWithConsoleQuery, renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createTestNavigation } from '@/test/navigation'
import AnnotationReply from '../index'
import useAnnotationConfig from '../use-annotation-config'

const embeddingModel = {
  embedding_provider_name: 'openai',
  embedding_model_name: 'text-embedding-3-small',
}

const unlimitedAnnotationQuota = { annotation_quota_limit: { size: 0, limit: 0 } }

const annotationConfig: AnnotationReplyConfig = {
  id: 'test-setting',
  enabled: true,
  score_threshold: 0.9,
  embedding_model: embeddingModel,
}

describe('annotation reply job status', () => {
  let originalFetch: typeof fetch

  beforeEach(() => {
    originalFetch = globalThis.fetch
    vi.useFakeTimers()
  })

  afterEach(() => {
    act(() => toast.dismiss())
    globalThis.fetch = originalFetch
    vi.useRealTimers()
  })

  it.each([
    ['enable', 'Vector index unavailable'],
    ['disable', 'Vector index unavailable'],
    ['enable', ''],
  ] as const)(
    'stops polling a failed %s job with error %j without changing the annotation config',
    async (action, errorMessage) => {
      let updatedConfig: AnnotationReplyConfig | undefined
      const requests: string[] = []
      let statusRequests = 0
      globalThis.fetch = async (input) => {
        const request = new Request(input)
        requests.push(`${request.method} ${new URL(request.url).pathname}`)
        if (request.method === 'POST')
          return Response.json({ job_id: 'test-job', job_status: 'waiting' })

        statusRequests += 1
        return Response.json({
          job_status: statusRequests === 1 ? 'error' : 'completed',
          error_msg: errorMessage,
        })
      }
      const { result } = renderHookWithConsoleQuery(
        () =>
          useAnnotationConfig({
            appId: 'test-app',
            annotationConfig: { ...annotationConfig, enabled: action === 'disable' },
            setAnnotationConfig: (config) => {
              updatedConfig = config
            },
          }),
        { features: unlimitedAnnotationQuota },
      )

      let outcome: Promise<unknown> | undefined
      await act(async () => {
        const operation =
          action === 'enable'
            ? result.current.handleEnableAnnotation(embeddingModel)
            : result.current.handleDisableAnnotation(embeddingModel)
        outcome = operation.catch((error: unknown) => error)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000)
      })

      const expectedMessage = errorMessage || 'common.api.actionFailed'
      await expect(outcome).resolves.toEqual(new Error(expectedMessage))
      expect(updatedConfig).toBeUndefined()
      expect(requests).toEqual([
        `POST /console/api/apps/test-app/annotation-reply/${action}`,
        `GET /console/api/apps/test-app/annotation-reply/${action}/status/test-job`,
      ])
    },
  )

  it('keeps annotation enabled until the disable job completes', async () => {
    let updatedConfig: AnnotationReplyConfig | undefined
    let statusRequests = 0
    globalThis.fetch = async (input) => {
      const request = new Request(input)
      if (request.method === 'POST')
        return Response.json({ job_id: 'test-job', job_status: 'waiting' })

      statusRequests += 1
      return Response.json({ job_status: statusRequests === 1 ? 'processing' : 'completed' })
    }
    const { result } = renderHookWithConsoleQuery(
      () =>
        useAnnotationConfig({
          appId: 'test-app',
          annotationConfig,
          setAnnotationConfig: (config) => {
            updatedConfig = config
          },
        }),
      { features: unlimitedAnnotationQuota },
    )

    let completion: Promise<void> | undefined
    await act(async () => {
      completion = result.current.handleDisableAnnotation(embeddingModel)
    })
    expect(statusRequests).toBe(1)
    expect(updatedConfig).toBeUndefined()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
      await completion
    })

    expect(statusRequests).toBe(2)
    expect(updatedConfig).toEqual({ ...annotationConfig, enabled: false })
  })

  async function startDisableJobAndSettle(jobStatus: 'completed' | 'error') {
    vi.useRealTimers()
    const user = userEvent.setup()
    let resolveJob: (response: Response) => void
    const status = new Promise<Response>((resolve) => {
      resolveJob = resolve
    })
    const actions: string[] = []
    globalThis.fetch = async (input) => {
      const request = new Request(input)
      const path = new URL(request.url).pathname
      if (path.endsWith('/default-model')) return Response.json({ data: null })
      if (path.includes('/workspaces/')) return Response.json({ data: [] })
      if (request.method === 'POST') {
        actions.push(path)
        return Response.json({ job_id: 'test-job', job_status: 'waiting' })
      }
      return status
    }
    const store = createFeaturesStore()
    store.getState().setFeatures({
      ...store.getState().features,
      annotationReply: annotationConfig,
    })
    const { NavigationProvider } = createTestNavigation({ url: '/app/test-app/configuration' })
    renderWithConsoleQuery(
      <NavigationProvider>
        <FeaturesContext value={store}>
          <AnnotationReply />
        </FeaturesContext>
        <AppToaster timeout={0} />
      </NavigationProvider>,
      { features: unlimitedAnnotationQuota },
    )

    const toggle = screen.getByRole('switch')
    await user.hover(toggle)
    expect(screen.getByRole('button', { name: 'common.operation.params' })).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'appDebug.feature.annotation.cacheManagement' }),
    ).toHaveAttribute('href', '/app/test-app/annotations')
    await user.click(toggle)

    expect(toggle).toHaveAttribute('aria-disabled', 'true')
    expect(toggle).toHaveAttribute('aria-busy', 'true')
    await user.unhover(toggle)
    await user.hover(toggle)
    expect(
      screen.queryByRole('button', { name: 'common.operation.params' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: 'appDebug.feature.annotation.cacheManagement' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('0.9')).toBeInTheDocument()
    expect(screen.getByText(embeddingModel.embedding_model_name)).toBeInTheDocument()
    await user.click(toggle)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(actions).toEqual(['/console/api/apps/test-app/annotation-reply/disable'])

    await act(async () => {
      resolveJob!(Response.json({ job_status: jobStatus, error_msg: 'Vector index unavailable' }))
    })

    expect(toggle).not.toHaveAttribute('aria-disabled', 'true')
    expect(toggle).not.toHaveAttribute('aria-busy', 'true')
    return toggle
  }

  it('shows read-only details until the disable job reports completed', async () => {
    const toggle = await startDisableJobAndSettle('completed')
    expect(toggle).not.toBeChecked()
  })

  it('shows read-only details until the disable job reports error', async () => {
    const toggle = await startDisableJobAndSettle('error')
    expect(toggle).toBeChecked()
    expect(screen.getAllByRole('dialog', { name: 'Vector index unavailable' })).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'common.operation.params' })).not.toBeDisabled()
    expect(
      screen.getByRole('link', { name: 'appDebug.feature.annotation.cacheManagement' }),
    ).toHaveAttribute('href', '/app/test-app/annotations')
  })

  async function startPendingAnnotationJob(
    action: 'enable' | 'disable',
    failedMethod: 'POST' | 'GET',
  ) {
    vi.useRealTimers()
    const user = userEvent.setup()
    const pending = createDeferred<Response>()
    const requests: string[] = []
    globalThis.fetch = async (input) => {
      const request = new Request(input)
      const path = new URL(request.url).pathname
      requests.push(`${request.method} ${path}`)
      if (request.method === failedMethod) return pending.promise
      return Response.json({ job_id: 'test-job', job_status: 'waiting' })
    }
    const config = { ...annotationConfig, enabled: action === 'disable' }
    const store = createFeaturesStore()
    store.getState().setFeatures({ ...store.getState().features, annotationReply: config })
    const queryClient = createConsoleQueryClient()
    seedModelProviderQueries(queryClient, [
      createModelCatalogFixture({
        models: [
          createCatalogModelFixture({
            model: embeddingModel.embedding_model_name,
            model_type: 'text-embedding',
          }),
        ],
      }),
    ])
    const { NavigationProvider } = createTestNavigation({ url: '/app/test-app/configuration' })
    renderWithConsoleQuery(
      <NuqsTestingAdapter>
        <NavigationProvider>
          <FeaturesContext value={store}>
            <AnnotationReply />
          </FeaturesContext>
          <AppToaster timeout={0} />
        </NavigationProvider>
      </NuqsTestingAdapter>,
      { queryClient, features: unlimitedAnnotationQuota },
    )

    const toggle = screen.getByRole('switch')
    await user.click(toggle)
    return { user, toggle, pending, requests, config, store }
  }

  async function settleAndAssertAnnotationFailure(params: {
    action: 'enable' | 'disable'
    failedMethod: 'POST' | 'GET'
    failure: 'network' | 'json' | 'proxy' | 'job'
    expectedMessage: string
    pending: ReturnType<typeof createDeferred<Response>>
    control: HTMLElement
    config: typeof annotationConfig
    store: ReturnType<typeof createFeaturesStore>
    toggle: HTMLElement
    requests: string[]
  }) {
    const {
      action,
      failedMethod,
      failure,
      expectedMessage,
      pending,
      control,
      config,
      store,
      toggle,
      requests,
    } = params

    await act(async () => {
      if (failure === 'network') pending.reject(new TypeError(expectedMessage))
      else if (failure === 'json')
        pending.resolve(
          Response.json(
            { code: 'internal_server_error', message: expectedMessage },
            { status: 500 },
          ),
        )
      else if (failure === 'proxy')
        pending.resolve(
          new Response('<html>upstream unavailable</html>', {
            status: 502,
            statusText: expectedMessage,
            headers: { 'content-type': 'text/html' },
          }),
        )
      else pending.resolve(Response.json({ job_status: 'error', error_msg: expectedMessage }))
    })

    const toastName = failure === 'network' ? 'requestErrors.generic.network' : expectedMessage
    expect(await screen.findByRole('dialog', { name: toastName })).toBeVisible()
    expect(screen.getAllByRole('dialog', { name: toastName })).toHaveLength(1)
    expect(control).not.toHaveAttribute('aria-busy', 'true')
    expect(control).not.toHaveAttribute('aria-disabled', 'true')
    expect(store.getState().features.annotationReply).toEqual(config)
    expect(toggle).toHaveAttribute('aria-checked', String(config.enabled))
    expect(requests).toEqual([
      `POST /console/api/apps/test-app/annotation-reply/${action}`,
      ...(failedMethod === 'GET'
        ? [`GET /console/api/apps/test-app/annotation-reply/${action}/status/test-job`]
        : []),
    ])
  }

  it.each([
    ['POST', 'network', 'Failed to fetch'],
    ['GET', 'network', 'Failed to fetch'],
    ['POST', 'json', 'Broker unavailable'],
    ['GET', 'job', 'Vector index unavailable'],
  ] as const)(
    'shows one error and preserves config when enable %s fails with %s',
    async (failedMethod, failure, expectedMessage) => {
      const { user, toggle, pending, requests, config, store } = await startPendingAnnotationJob(
        'enable',
        failedMethod,
      )
      const control = screen.getByRole('button', { name: /initSetup.confirmBtn/ })
      await user.click(control)
      await waitFor(() => expect(requests).toHaveLength(failedMethod === 'POST' ? 1 : 2))
      expect(control).toHaveAttribute('aria-disabled', 'true')

      await settleAndAssertAnnotationFailure({
        action: 'enable',
        failedMethod,
        failure,
        expectedMessage,
        pending,
        control,
        config,
        store,
        toggle,
        requests,
      })
      expect(screen.getByRole('dialog', { name: /initSetup.title/ })).toBeVisible()
    },
  )

  it.each([
    ['POST', 'network', 'Failed to fetch'],
    ['GET', 'network', 'Failed to fetch'],
    ['GET', 'proxy', 'Bad Gateway'],
  ] as const)(
    'shows one error and preserves config when disable %s fails with %s',
    async (failedMethod, failure, expectedMessage) => {
      const { toggle, pending, requests, config, store } = await startPendingAnnotationJob(
        'disable',
        failedMethod,
      )
      await waitFor(() => expect(requests).toHaveLength(failedMethod === 'POST' ? 1 : 2))
      expect(toggle).toHaveAttribute('aria-disabled', 'true')
      expect(toggle).toHaveAttribute('aria-busy', 'true')

      await settleAndAssertAnnotationFailure({
        action: 'disable',
        failedMethod,
        failure,
        expectedMessage,
        pending,
        control: toggle,
        config,
        store,
        toggle,
        requests,
      })
    },
  )
})
