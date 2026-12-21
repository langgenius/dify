import type { DatasetApiKeyScopeSelection } from '../dataset-scope-dialog'
import type { consoleClient } from '@/service/console'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { DatasetScopeDialog } from '../dataset-scope-dialog'

type Space = Awaited<ReturnType<typeof consoleClient.knowledgeFs.spaces.get>>['data'][number]

const dataset = (id: string, name: string) =>
  createDatasetFixture({ id, name, embedding_available: true })

const datasetPage = (data: ReturnType<typeof dataset>[], pageNum = 1, has_more = false) => ({
  data,
  page: pageNum,
  limit: 20,
  total: data.length,
  has_more,
})

const space = (id: string, name: string): Space => ({
  control_space_id: id,
  created_at: '2026-08-18T00:00:00Z',
  knowledge_space_id: id,
  linked_apps: 0,
  owner_account_id: 'account-1',
  permission_keys: [
    'knowledge_space_read',
    'knowledge_space_query',
    'knowledge_space_access_config',
  ],
  resource_version: 1,
  state: 'active',
  technical_status: 'available',
  technical_summary: {
    knowledge_space_id: id,
    name,
    revision: 1,
    slug: id,
    description: null,
    document_count: 0,
  },
  updated_at: '2026-08-18T00:00:00Z',
  visibility: 'only_me',
})

const spacePage = (data: Space[], pageNum = 1, has_more = false) => ({
  data,
  page: pageNum,
  limit: 20,
  has_more,
})

const fake = setupFakeApi(() => ({
  console: {
    datasets: {
      get: () => datasetPage([]),
    },
    knowledgeFs: {
      spaces: {
        get: () => spacePage([]),
      },
    },
  },
}))

async function renderScopeDialog({
  knowledgeFsEnabled = true,
  onConfirm = vi.fn<(selection: DatasetApiKeyScopeSelection) => void>(),
}: {
  knowledgeFsEnabled?: boolean
  onConfirm?: ReturnType<typeof vi.fn<(selection: DatasetApiKeyScopeSelection) => void>>
} = {}) {
  const { wrapper: Providers } = createConsoleQueryWrapper({
    features: { enable_knowledge_fs: knowledgeFsEnabled },
  })
  const screen = await render(
    <Providers>
      <DatasetScopeDialog
        open
        onOpenChange={vi.fn()}
        isCreating={false}
        createDisabled={false}
        onConfirm={onConfirm}
      />
    </Providers>,
  )
  const dialog = page.getByRole('dialog', { name: 'appApi.apiKeyModal.addTitle' })
  await dialog.getByRole('radio', { name: /appApi\.apiKeyModal\.scopeSpecificDatasets/ }).click()
  const input = dialog.getByRole('combobox', {
    name: 'appApi.apiKeyModal.selectedKnowledgeBases',
  })
  await expect.element(input).toBeVisible()
  return { screen, dialog, input, onConfirm }
}

describe('DatasetScopeDialog', () => {
  it('picks multiple knowledge bases across groups into chips, supports keyboard and button removal, and splits confirmed ids', async () => {
    await page.viewport(800, 720)
    const allDatasets = [
      dataset('11111111-1111-4111-8111-111111111111', 'Alpha Dataset'),
      dataset('22222222-2222-4222-8222-222222222222', 'Beta Dataset'),
    ]
    const allSpaces = [
      space('33333333-3333-4333-8333-333333333333', 'Alpha Space'),
      space('44444444-4444-4444-8444-444444444444', 'Gamma Space'),
    ]

    fake.console.datasets.get.mockImplementation((input) => {
      const keyword = input?.query?.keyword?.toLowerCase() ?? ''
      return datasetPage(
        keyword ? allDatasets.filter((d) => d.name.toLowerCase().includes(keyword)) : allDatasets,
      )
    })
    fake.console.knowledgeFs.spaces.get.mockImplementation((input) => {
      const term = input?.query?.query?.toLowerCase() ?? ''
      return spacePage(
        term
          ? allSpaces.filter((s) => (s.technical_summary?.name ?? '').toLowerCase().includes(term))
          : allSpaces,
      )
    })

    const { dialog, input, onConfirm } = await renderScopeDialog({ knowledgeFsEnabled: true })
    await expect
      .element(input)
      .toHaveAttribute('placeholder', 'appApi.apiKeyModal.searchKnowledgeBases')
    await expect.element(input).not.toHaveAttribute('aria-description')
    // Empty chips container must not carry the toolbar role or label.
    await expect
      .element(dialog.getByRole('toolbar', { name: 'appApi.apiKeyModal.selectedKnowledgeBases' }))
      .not.toBeInTheDocument()

    await input.click()
    const listbox = page.getByRole('listbox', {
      name: 'appApi.apiKeyModal.scopeSpecificDatasets',
    })
    await expect.element(listbox).toBeVisible()

    // Popup anchors to the full ComboboxInputGroup width, not just the inner input.
    const inputGroup = input.element().closest('[role="group"]')!
    const popupEl = listbox.element().closest('[data-dify-combobox-popup]')!
    await expect
      .poll(() =>
        Math.abs(popupEl.getBoundingClientRect().width - inputGroup.getBoundingClientRect().width),
      )
      .toBeLessThanOrEqual(2)

    // Without a search query, picking multiple options keeps the popup open.
    const gammaSpace = listbox.getByRole('option', { name: 'Gamma Space' })
    const betaDataset = listbox.getByRole('option', { name: 'Beta Dataset' })
    await expect.element(gammaSpace).toBeVisible()
    await gammaSpace.click()
    await expect.element(gammaSpace).toHaveAttribute('aria-selected', 'true')
    await betaDataset.click()
    await expect.element(betaDataset).toHaveAttribute('aria-selected', 'true')

    // Searching filters both sources; picking a filtered match adds a chip and clears the query.
    await userEvent.fill(input, 'Alpha')
    await expect.element(listbox.getByRole('option', { name: 'Alpha Space' })).toBeVisible()
    await expect.element(listbox.getByRole('option', { name: 'Alpha Dataset' })).toBeVisible()
    await expect
      .element(listbox.getByRole('option', { name: 'Beta Dataset' }))
      .not.toBeInTheDocument()

    await listbox.getByRole('option', { name: 'Alpha Space' }).click()
    await expect.element(input).toHaveValue('')
    await expect.element(listbox).not.toBeInTheDocument()

    // Once chips exist, placeholder clears, input exposes count + arrow-key hint via aria-description,
    // and the chips toolbar carries its label and Knowledge Space badge.
    await expect.element(input).toHaveAttribute('placeholder', '')
    await expect
      .element(input)
      .toHaveAttribute(
        'aria-description',
        'appApi.apiKeyModal.selectedKnowledgeBasesCount:{"count":3} appApi.apiKeyModal.chipFocusHintLtr',
      )
    const chipsToolbar = dialog.getByRole('toolbar', {
      name: 'appApi.apiKeyModal.selectedKnowledgeBases',
    })
    await expect.element(chipsToolbar).toBeVisible()
    await expect
      .element(chipsToolbar.getByText('appApi.apiKeyModal.knowledgeSpaceBadge').first())
      .toBeVisible()

    // Clicking a chip remove button removes that chip.
    await chipsToolbar.getByRole('button', { name: 'common.operation.remove Beta Dataset' }).click()
    await expect
      .element(input)
      .toHaveAttribute(
        'aria-description',
        'appApi.apiKeyModal.selectedKnowledgeBasesCount:{"count":2} appApi.apiKeyModal.chipFocusHintLtr',
      )

    // Backspace from the empty input removes the last chip (Alpha Space).
    await input.click()
    await expect.element(input).toHaveFocus()
    await userEvent.keyboard('{Backspace}')
    await expect
      .element(input)
      .toHaveAttribute(
        'aria-description',
        'appApi.apiKeyModal.selectedKnowledgeBasesCount:{"count":1} appApi.apiKeyModal.chipFocusHintLtr',
      )

    // Re-add Alpha Dataset via search so both datasetIds and knowledgeSpaceIds are populated on submit.
    await userEvent.fill(input, 'Alpha Dataset')
    await page.getByRole('option', { name: 'Alpha Dataset' }).click()
    await expect.element(listbox).not.toBeInTheDocument()

    await dialog.getByRole('button', { name: 'common.operation.create' }).click()
    expect(onConfirm).toHaveBeenCalledWith({
      datasetIds: ['11111111-1111-4111-8111-111111111111'],
      knowledgeSpaceIds: ['44444444-4444-4444-8444-444444444444'],
    })
  })

  it('shows loading and empty states without flashing no-data during loading or errors, and restores input focus after retry and load more', async () => {
    await page.viewport(800, 720)
    const initialLoad = hold(fake.console.datasets.get)

    const { input } = await renderScopeDialog({ knowledgeFsEnabled: false })
    await input.click()

    await initialLoad.arrived
    await expect.element(page.getByText('common.loading')).toBeVisible()
    await expect.element(page.getByText('common.noData')).not.toBeInTheDocument()

    // Resolving with zero items transitions to No data.
    initialLoad.resolve(datasetPage([]))
    await expect.element(page.getByText('common.noData')).toBeVisible()

    // Searching into a failed page shows alert + Retry without No data, and Retry returns focus to input.
    fake.console.datasets.get.mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Datasets unavailable' })
    })
    fake.console.datasets.get.mockImplementation((input) => {
      const pageNum = input?.query?.page ?? 1
      if (pageNum === 1) {
        return datasetPage(
          [dataset('11111111-1111-4111-8111-111111111111', 'Docs Page 1')],
          1,
          true,
        )
      }
      return datasetPage([dataset('22222222-2222-4222-8222-222222222222', 'Docs Page 2')], 2, false)
    })

    await userEvent.fill(input, 'Docs')
    const alert = page.getByRole('alert')
    await expect.element(alert).toMatchTextContent(/appApi\.apiKeyModal\.loadDatasetsError/)
    await expect.element(page.getByText('common.noData')).not.toBeInTheDocument()

    await alert.getByRole('button', { name: 'common.operation.retry' }).click()
    await expect.element(page.getByRole('option', { name: 'Docs Page 1' })).toBeVisible()
    await expect.element(input).toHaveFocus()

    // Load more appends page 2 and returns focus to input once the button unmounts.
    const loadMoreButton = page.getByRole('button', { name: 'appApi.apiKeyModal.loadMoreDatasets' })
    await loadMoreButton.click()
    await expect.element(page.getByRole('option', { name: 'Docs Page 2' })).toBeVisible()
    await expect.element(loadMoreButton).not.toBeInTheDocument()
    await expect.element(input).toHaveFocus()
  })
})
