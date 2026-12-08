import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import evaluation from '@/i18n/locales/en-US/evaluation.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import { createHttpError } from '@/service/http-error'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestQueryClient } from '@/test/query-client'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import EvaluationTargetWorkflowGuard from '../evaluation-target-workflow-guard'

const TARGET_ID = '5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d'
vi.unmock('react-i18next')

const api = vi.hoisted(() => ({
  appPublishedWorkflow: vi.fn(),
  snippetPublishedWorkflow: vi.fn(),
}))

// boundary: Published App and Snippet workflows are loaded through generated Console queries.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflows.publish.get': api.appPublishedWorkflow,
      'snippets.bySnippetId.workflows.publish.get': api.snippetPublishedWorkflow,
    }),
  }
})

const startWorkflow = createWorkflowResponseFixture({
  graph: { nodes: [{ id: 'start-1', data: { type: 'start', variables: [] } }], edges: [] },
})
const triggerWorkflow = createWorkflowResponseFixture({
  graph: { nodes: [{ id: 'webhook-1', data: { type: 'trigger-webhook' } }], edges: [] },
})

const httpError = (status: number, message: string) =>
  createHttpError({ status, statusText: '', headers: new Headers() }, { message })

beforeEach(() => {
  api.appPublishedWorkflow.mockReset().mockResolvedValue(startWorkflow)
  api.snippetPublishedWorkflow.mockReset().mockResolvedValue(startWorkflow)
})

async function renderGuard(resourceType: 'apps' | 'snippets') {
  onTestFinished(guardUnexpectedFetch())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common, evaluation, plugin } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })

  const queryClient = createTestQueryClient()
  seedSystemFeatures(queryClient)

  return render(
    <QueryClientTestProvider queryClient={queryClient}>
      <I18nextProvider i18n={i18n}>
        <EvaluationTargetWorkflowGuard resourceType={resourceType} resourceId={TARGET_ID}>
          <button type="button">Run evaluation</button>
        </EvaluationTargetWorkflowGuard>
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
}

it('blocks a published trigger workflow before showing app evaluation controls', async () => {
  api.appPublishedWorkflow.mockResolvedValue(triggerWorkflow)
  const screen = await renderGuard('apps')

  await expect
    .element(screen.getByRole('status'))
    .toHaveTextContent(
      'Trigger-started workflows cannot be evaluated. Publish a workflow with a User Input start node.',
    )
  await expect
    .element(screen.getByRole('button', { name: 'Run evaluation' }))
    .not.toBeInTheDocument()
})

it('blocks a published trigger workflow before showing snippet evaluation controls', async () => {
  api.snippetPublishedWorkflow.mockResolvedValue(triggerWorkflow)
  const screen = await renderGuard('snippets')

  await expect
    .element(screen.getByRole('status'))
    .toHaveTextContent(
      'Trigger-started workflows cannot be evaluated. Publish a workflow with a User Input start node.',
    )
  await expect
    .element(screen.getByRole('button', { name: 'Run evaluation' }))
    .not.toBeInTheDocument()
})

it('keeps evaluation available for a Start node with no input variables', async () => {
  const screen = await renderGuard('apps')

  await expect.element(screen.getByRole('button', { name: 'Run evaluation' })).toBeVisible()
  await expect.element(screen.getByRole('status')).not.toBeInTheDocument()
})

async function expectUnpublishedPreview(
  screen: Awaited<ReturnType<typeof renderGuard>>,
  { prompt, orchestrateHref }: { prompt: string; orchestrateHref: string },
) {
  await expect.element(screen.getByText(prompt)).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Go to Orchestrate' }))
    .toHaveAttribute('href', orchestrateHref)
  const learnMore = screen.getByRole('link', { name: /^Learn more/ }).first()
  await expect.element(learnMore).toHaveAttribute('href', expect.stringContaining('/evaluate/'))
  await expect.element(learnMore).not.toHaveAttribute('aria-disabled')
  await expect.element(screen.getByRole('button', { name: 'Add Metric' })).toBeDisabled()
  await expect.element(screen.getByRole('button', { name: 'Upload & Run Test' })).toBeDisabled()
  await expect
    .element(screen.getByRole('button', { name: 'Run evaluation' }))
    .not.toBeInTheDocument()
}

it('previews app evaluation and links back to the editor before the workflow is published', async () => {
  // The backend answers an unpublished target with a `null` body.
  api.appPublishedWorkflow.mockResolvedValue(null)
  const screen = await renderGuard('apps')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your workflow before setting up evaluation.',
    orchestrateHref: `/app/${TARGET_ID}/workflow`,
  })
  expect(api.appPublishedWorkflow).toHaveBeenCalledOnce()
})

it('treats a missing published app workflow as unpublished', async () => {
  api.appPublishedWorkflow.mockRejectedValue(httpError(404, 'Published workflow not found'))
  const screen = await renderGuard('apps')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your workflow before setting up evaluation.',
    orchestrateHref: `/app/${TARGET_ID}/workflow`,
  })
})

it('previews snippet evaluation and links back to the editor before the snippet is published', async () => {
  api.snippetPublishedWorkflow.mockResolvedValue(null)
  const screen = await renderGuard('snippets')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your snippet before setting up evaluation.',
    orchestrateHref: `/snippets/${TARGET_ID}/orchestrate`,
  })
})

it('offers a retry instead of the preview when the publish check fails', async () => {
  api.appPublishedWorkflow.mockRejectedValueOnce(httpError(500, 'Server error'))
  const screen = await renderGuard('apps')

  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent('The published version could not be checked. Please try again.')
  await expect
    .element(screen.getByRole('link', { name: 'Go to Orchestrate' }))
    .not.toBeInTheDocument()

  await screen.getByRole('button', { name: 'Try Again' }).click()

  await expect.element(screen.getByRole('button', { name: 'Run evaluation' })).toBeVisible()
})
