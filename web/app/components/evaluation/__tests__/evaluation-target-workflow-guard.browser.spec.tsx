import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import evaluation from '@/i18n/locales/en-US/evaluation.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, installFakeApi, route } from '@/test/fake-api'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestQueryClient } from '@/test/query-client'
import EvaluationTargetWorkflowGuard from '../evaluation-target-workflow-guard'

const TARGET_ID = '5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d'
vi.unmock('react-i18next')

const startWorkflow = createWorkflowResponseFixture({
  graph: { nodes: [{ id: 'start-1', data: { type: 'start', variables: [] } }], edges: [] },
})
const triggerWorkflow = createWorkflowResponseFixture({
  graph: { nodes: [{ id: 'webhook-1', data: { type: 'trigger-webhook' } }], edges: [] },
})

function fakePublishedWorkflow(workflow: typeof startWorkflow) {
  const fake = installFakeApi({
    console: {
      apps: { byAppId: { workflows: { publish: { get: async () => workflow } } } },
      snippets: { bySnippetId: { workflows: { publish: { get: async () => workflow } } } },
    },
  })
  onTestFinished(fake)
  return fake
}

// The backend answers an unpublished target with a `null` body, which the generated contract does
// not declare, so these requests go through plain routes instead of contract-validated handlers.
function fakeUnpublishedWorkflow() {
  const fake = installFakeApi({
    routes: [
      route('GET', 'console', '/apps/:app_id/workflows/publish', () => null),
      route('GET', 'console', '/snippets/:snippet_id/workflows/publish', () => null),
    ],
  })
  onTestFinished(fake)
  return fake
}

async function renderGuard(resourceType: 'apps' | 'snippets') {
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
  fakePublishedWorkflow(triggerWorkflow)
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
  fakePublishedWorkflow(triggerWorkflow)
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
  fakePublishedWorkflow(startWorkflow)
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
  const fake = fakeUnpublishedWorkflow()
  const screen = await renderGuard('apps')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your workflow before setting up evaluation.',
    orchestrateHref: `/app/${TARGET_ID}/workflow`,
  })
  expect(fake.route('GET', 'console', '/apps/:app_id/workflows/publish')).toHaveBeenCalledOnce()
})

it('treats a missing published app workflow as unpublished', async () => {
  const fake = fakePublishedWorkflow(startWorkflow)
  fake.console.apps.byAppId.workflows.publish.get.mockRejectedValue(
    apiError({ status: 404, message: 'Published workflow not found' }),
  )
  const screen = await renderGuard('apps')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your workflow before setting up evaluation.',
    orchestrateHref: `/app/${TARGET_ID}/workflow`,
  })
})

it('previews snippet evaluation and links back to the editor before the snippet is published', async () => {
  fakeUnpublishedWorkflow()
  const screen = await renderGuard('snippets')

  await expectUnpublishedPreview(screen, {
    prompt: 'Publish your snippet before setting up evaluation.',
    orchestrateHref: `/snippets/${TARGET_ID}/orchestrate`,
  })
})

it('offers a retry instead of the preview when the publish check fails', async () => {
  const fake = fakePublishedWorkflow(startWorkflow)
  fake.console.apps.byAppId.workflows.publish.get.mockRejectedValueOnce(
    apiError({ status: 500, message: 'Server error' }),
  )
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
