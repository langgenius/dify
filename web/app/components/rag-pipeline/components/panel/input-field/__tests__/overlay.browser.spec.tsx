import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { Workflow } from '@/app/components/workflow'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import { BlockEnum } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createTestNavigation } from '@/test/next-navigation'
import { createRagPipelineSliceSlice } from '../../../../store'
import InputFieldButton from '../../../rag-pipeline-header/input-field-button'
import RagPipelinePanel from '../../index'

const pipelineId = '019a0000-0000-7000-8000-000000000002'

// boundary: use English copy so Chromium measures real form and action-bar dimensions.
vi.mock('react-i18next', async (importOriginal) => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const resources = {
    appDebug: (await import('@/i18n/locales/en-US/app-debug.json')).default,
    common: (await import('@/i18n/locales/en-US/common.json')).default,
    datasetPipeline: (await import('@/i18n/locales/en-US/dataset-pipeline.json')).default,
    workflow: (await import('@/i18n/locales/en-US/workflow.json')).default,
    workflowDebug: (await import('@/i18n/locales/en-US/workflow-debug.json')).default,
  }
  return {
    ...(await importOriginal<typeof import('react-i18next')>()),
    ...createReactI18nextMock(
      Object.fromEntries(
        Object.entries(resources).flatMap(([ns, messages]) =>
          Object.entries(messages).map(([key, value]) => [`${ns}.${key}`, value]),
        ),
      ),
    ),
  }
})

setupFakeApi({
  console: {
    files: {
      upload: { get: () => createFileUploadConfigFixture() },
      supportType: { get: () => ({ allowed_extensions: ['txt', 'pdf'] }) },
    },
    rag: {
      pipelines: {
        byPipelineId: {
          workflows: {
            draft: {
              variables: { get: () => ({ items: [], total: 0 }) },
              preProcessing: { parameters: { get: () => ({ variables: [] }) } },
              processing: { parameters: { get: () => ({ variables: [] }) } },
            },
          },
        },
      },
    },
    workspaces: { current: { agentProviders: { get: () => [] } } },
  },
})

const isCenterReachable = (element: Element) => {
  const { x, y, width, height } = element.getBoundingClientRect()
  if (width <= 0 || height <= 0) return false
  return element.contains(document.elementFromPoint(x + width / 2, y + height / 2))
}

async function renderPipelineEditor(viewportWidth = 1660, viewportHeight = 808) {
  const nodes = [
    createNode({
      id: 'file',
      position: { x: 80, y: 100 },
      data: {
        type: BlockEnum.DataSource,
        title: 'File',
        desc: '',
        provider_type: 'local_file',
        provider_name: 'Local File',
        plugin_id: 'datasource-plugin',
        datasource_name: 'local',
        datasource_label: 'File',
        datasource_parameters: {},
        datasource_configurations: {},
        fileExtensions: ['txt', 'pdf'],
      } satisfies DataSourceNodeType,
    }),
  ]
  const { NavigationProvider } = createTestNavigation({
    url: `/datasets/${TEST_DATASET_ID}/pipeline`,
    params: { datasetId: TEST_DATASET_ID },
  })

  await page.viewport(viewportWidth, viewportHeight)
  return renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <EventEmitterContextProvider>
          <DatasetsDetailProvider nodes={nodes}>
            <div className="relative h-dvh w-dvw">
              <Workflow
                nodes={nodes}
                edges={[]}
                viewport={{ x: 0, y: 0, zoom: 1 }}
                sidePanel={<RagPipelinePanel />}
              >
                <div className="absolute inset-e-2 top-2">
                  <InputFieldButton />
                </div>
              </Workflow>
            </div>
          </DatasetsDetailProvider>
        </EventEmitterContextProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      resource: { kind: 'knowledge-pipeline', pipelineId },
      injectWorkflowStoreSliceFn: createRagPipelineSliceSlice,
      historyStore: { nodes, edges: [] },
    },
  )
}

it('flips the input field editor overlay across widths without colliding with canvas controls', async () => {
  const screen = await renderPipelineEditor(1660, 808)

  await screen.getByText('File', { exact: true }).click()
  await expect
    .element(screen.getByRole('region', { name: 'File Node configuration panel' }))
    .toBeVisible()
  await screen.getByRole('button', { name: 'Input Field' }).click()
  const inputPanel = screen.getByRole('region', { name: 'User Input Fields' })
  await expect.element(inputPanel).toBeVisible()

  await inputPanel.getByRole('button', { name: 'Add' }).last().click()
  const editor = screen.getByRole('dialog', { name: 'Add Input Field' })
  await expect.element(editor).toBeVisible()
  await editor.getByRole('combobox', { name: /Field Type/ }).click()
  await screen.getByRole('option', { name: /^Number/ }).click()
  await editor.getByRole('button', { name: /Show All Settings/ }).click()
  await editor.getByRole('textbox', { name: /Variable Name/ }).fill('review_field')

  const minimap = screen.getByRole('img', { name: 'React Flow mini map' })
  const zoomIn = screen.getByRole('button', { name: 'Zoom In' })
  const submit = editor.getByRole('button', { name: 'Submit' })

  // Wide viewport: editor sits on the inline-start side of Input Field above the bottom action bar.
  await expect
    .poll(
      () =>
        editor.element().getBoundingClientRect().right <=
        inputPanel.element().getBoundingClientRect().left,
    )
    .toBe(true)
  await expect.poll(() => isCenterReachable(submit.element())).toBe(true)
  await expect.poll(() => isCenterReachable(zoomIn.element())).toBe(true)
  await zoomIn.click()
  await expect.element(screen.getByRole('button', { name: /^\d+%$/ })).not.toHaveTextContent('100%')
  await expect.element(editor).toBeVisible()

  // Medium viewport: editor flips to inline-end over the node panel so minimap, zoom, and Submit stay unobstructed.
  await page.viewport(1240, 808)
  await expect
    .poll(() => {
      const editorRect = editor.element().getBoundingClientRect()
      const panelRect = inputPanel.element().getBoundingClientRect()
      return editorRect.left >= panelRect.right && editorRect.right <= 1240
    })
    .toBe(true)
  await expect.poll(() => isCenterReachable(minimap.element())).toBe(true)
  await expect.poll(() => isCenterReachable(submit.element())).toBe(true)
  await submit.click()
  await expect.element(editor).not.toBeInTheDocument()
  await expect.element(inputPanel.getByText('review_field', { exact: true }).first()).toBeVisible()

  // Narrow viewport: editor flips within the viewport bounds and dismisses via Escape.
  await page.viewport(1000, 808)
  await inputPanel.getByRole('button', { name: 'Add' }).last().click()
  await expect.element(editor).toBeVisible()
  await expect
    .poll(() => {
      const editorRect = editor.element().getBoundingClientRect()
      const panelRect = inputPanel.element().getBoundingClientRect()
      return editorRect.left >= panelRect.right && editorRect.right <= 1000
    })
    .toBe(true)
  await userEvent.keyboard('{Escape}')
  await expect.element(editor).not.toBeInTheDocument()
})

it('flips and clamps the preview overlay across widths and closes with Escape or its owner', async () => {
  const screen = await renderPipelineEditor(1660, 808)

  await screen.getByText('File', { exact: true }).click()
  await expect
    .element(screen.getByRole('region', { name: 'File Node configuration panel' }))
    .toBeVisible()
  await screen.getByRole('button', { name: 'Input Field' }).click()
  const inputPanel = screen.getByRole('region', { name: 'User Input Fields' })
  const previewTrigger = inputPanel.getByRole('button', { name: 'Preview' })
  await previewTrigger.click()

  const previewDialog = screen.getByRole('dialog', { name: 'Preview' })
  await expect.element(previewDialog).toBeVisible()
  await expect
    .poll(() => {
      const previewRect = previewDialog.element().getBoundingClientRect()
      const panelRect = inputPanel.element().getBoundingClientRect()
      return (
        previewRect.right <= panelRect.left && Math.abs(previewRect.height - panelRect.height) <= 2
      )
    })
    .toBe(true)

  // Medium and narrow viewports: preview flips over the node panel and clamps to available width.
  await page.viewport(1000, 808)
  await expect
    .poll(() => {
      const previewRect = previewDialog.element().getBoundingClientRect()
      const panelRect = inputPanel.element().getBoundingClientRect()
      return (
        previewRect.left >= panelRect.right && previewRect.right <= 1000 && previewRect.width > 300
      )
    })
    .toBe(true)

  await userEvent.keyboard('{Escape}')
  await expect.element(previewDialog).not.toBeInTheDocument()
  await expect.element(previewTrigger).toHaveFocus()

  await previewTrigger.click()
  await expect.element(previewDialog).toBeVisible()
  await inputPanel.getByRole('button', { name: 'Close' }).click()
  await expect.element(inputPanel).not.toBeInTheDocument()
  await expect.element(previewDialog).not.toBeInTheDocument()
})

it('keeps docked side panels above the minimap at a narrow width', async () => {
  const screen = await renderPipelineEditor(1000, 808)
  await screen.getByText('File', { exact: true }).click()
  await screen.getByRole('button', { name: 'Input Field' }).click()
  const inputPanel = screen.getByRole('region', { name: 'User Input Fields' })
  const nodePanel = screen.getByRole('region', { name: 'File Node configuration panel' })
  const minimap = screen.getByRole('img', { name: 'React Flow mini map' })
  await expect.element(inputPanel).toBeVisible()
  await expect.element(nodePanel.getByText('Supported file formats')).toBeVisible()
  await expect.element(minimap).toBeVisible()

  const panel = inputPanel.element()
  const panelRect = panel.getBoundingClientRect()
  const minimapRect = minimap.element().getBoundingClientRect()
  const left = Math.max(panelRect.left, minimapRect.left)
  const right = Math.min(panelRect.right, minimapRect.right)
  const top = Math.max(panelRect.top, minimapRect.top)
  const bottom = Math.min(panelRect.bottom, minimapRect.bottom)
  expect(left).toBeLessThan(right)
  expect(top).toBeLessThan(bottom)

  const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2)
  expect(panel.contains(hit)).toBe(true)

  await inputPanel.getByRole('button', { name: 'Close' }).click()
  await expect.element(inputPanel).not.toBeInTheDocument()
  await expect.poll(() => isCenterReachable(minimap.element())).toBe(true)
})
