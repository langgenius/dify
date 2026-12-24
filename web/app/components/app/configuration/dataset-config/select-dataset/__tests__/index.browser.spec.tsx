import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { render } from '@/test/render-with-router'
import SelectDataSet from '../index'

const dataset = (id: string, overrides: Partial<DatasetDetailWithPartialMembersResponse> = {}) =>
  createDatasetFixture({ id, name: id, embedding_available: true, ...overrides })
const response = (data: ReturnType<typeof dataset>[], page = 1, has_more = false) => ({
  data,
  page,
  limit: 20,
  total: data.length,
  has_more,
})
async function setup({
  selectedIds = [],
  canCreate = true,
  initiallyOpen = true,
}: { selectedIds?: string[]; canCreate?: boolean; initiallyOpen?: boolean } = {}) {
  const { wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: canCreate ? ['dataset.create_and_management'] : [],
  })
  function Caller() {
    const [open, setOpen] = useState(initiallyOpen)
    const [selected, setSelected] = useState<DatasetDetailWithPartialMembersResponse[]>([])
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Select knowledge
        </button>
        <SelectDataSet
          isShow={open}
          selectedIds={selected.length ? selected.map((item) => item.id) : selectedIds}
          onClose={() => setOpen(false)}
          onSelect={(items) => {
            setSelected(items)
            setOpen(false)
          }}
        />
        <ul aria-label="Selected knowledge">
          {selected.map((item) => (
            <li key={item.id}>{item.name}</li>
          ))}
        </ul>
      </>
    )
  }
  return render(
    <Providers>
      <Caller />
    </Providers>,
  )
}
const fake = setupFakeApi(() => ({ console: { datasets: { get: () => response([]) } } }))

it('adds available knowledge through the real selector and leaves unavailable entries disabled', async () => {
  fake.console.datasets.get.mockResolvedValue(
    response([
      dataset('Available'),
      dataset('Unavailable', { embedding_available: false, provider: 'external' }),
    ]),
  )
  const screen = await setup()
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByRole('button', { name: /^Unavailable/ })).toBeDisabled()
  await dialog.getByRole('button', { name: /^Available/ }).click()
  await expect.element(dialog.getByText('1 appDebug.feature.dataSet.selected')).toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.add', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('list', { name: 'Selected knowledge' }).getByRole('listitem'))
    .toHaveTextContent('Available')
})

it('offers dataset creation when the result is empty and the user has permission', async () => {
  const screen = await setup({ canCreate: true })
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByText('appDebug.feature.dataSet.noDataSet')).toBeVisible()
  await expect
    .element(dialog.getByRole('link', { name: 'appDebug.feature.dataSet.toCreate' }))
    .toHaveAttribute('href', '/datasets/create')
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.add', exact: true }))
    .toBeDisabled()
})

it('hides dataset creation when the result is empty and the user lacks permission', async () => {
  const screen = await setup({ canCreate: false })
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByText('appDebug.feature.dataSet.noDataSet')).toBeVisible()
  await expect
    .element(dialog.getByRole('link', { name: 'appDebug.feature.dataSet.toCreate' }))
    .not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.add', exact: true }))
    .toBeDisabled()
})

it('initializes selection from the caller and cancels an unconfirmed deselection', async () => {
  fake.console.datasets.get.mockResolvedValue(response([dataset('Existing')]))
  const screen = await setup({ selectedIds: ['Existing'] })
  const dialog = screen.getByRole('dialog')
  const count = dialog.getByText('1 appDebug.feature.dataSet.selected')
  await expect.element(count).toBeVisible()
  await dialog.getByRole('button', { name: /^Existing/ }).click()
  await expect.element(count).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Select knowledge' }).click()
  await expect.element(count).toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.add', exact: true }).click()
  await expect
    .element(screen.getByRole('list', { name: 'Selected knowledge' }).getByRole('listitem'))
    .toHaveTextContent('Existing')
})

it('appends the next page after native scrolling while keeping the first page and one pending request', async () => {
  const next = createDeferred<ReturnType<typeof response>>()
  fake.console.datasets.get
    .mockResolvedValueOnce(
      response(
        Array.from({ length: 20 }, (_, index) => dataset(`Dataset ${index + 1}`)),
        1,
        true,
      ),
    )
    .mockReturnValueOnce(next.promise)
  const screen = await setup()
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByRole('button', { name: /^Dataset 20 / })).toBeInTheDocument()
  dialog
    .getByRole('button', { name: /^Dataset 20 / })
    .element()
    .scrollIntoView({ block: 'end' })
  await vi.waitFor(() => expect(fake.console.datasets.get).toHaveBeenCalledTimes(2))
  await expect.element(dialog.getByRole('button', { name: /^Dataset 1 / })).toBeInTheDocument()
  next.resolve(response([dataset('Final dataset')], 2))
  const last = dialog.getByRole('button', { name: /^Final dataset/ })
  await expect.element(last).toBeInTheDocument()
  last.element().scrollIntoView({ block: 'end' })
  await last.click()
  await dialog.getByRole('button', { name: 'common.operation.add', exact: true }).click()
  await expect
    .element(screen.getByRole('list', { name: 'Selected knowledge' }).getByRole('listitem'))
    .toHaveTextContent('Final dataset')
  expect(fake.console.datasets.get).toHaveBeenCalledTimes(2)
})

it('requests the next page only after the list scrolls near its end', async () => {
  fake.console.datasets.get
    .mockResolvedValueOnce(
      response(
        Array.from({ length: 20 }, (_, index) => dataset(`Dataset ${index + 1}`)),
        1,
        true,
      ),
    )
    .mockResolvedValueOnce(response([dataset('Final dataset')], 2))
  const screen = await setup()
  const dialog = screen.getByRole('dialog')
  const lastOfFirstPage = dialog.getByRole('button', { name: /^Dataset 20 / })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  await new Promise<void>((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
  )
  expect(fake.console.datasets.get).toHaveBeenCalledOnce()

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect.element(dialog.getByRole('button', { name: /^Final dataset/ })).toBeInTheDocument()
  expect(fake.console.datasets.get).toHaveBeenCalledTimes(2)
})

it('keeps loading when the first page has no selectable knowledge', async () => {
  fake.console.datasets.get
    .mockResolvedValueOnce(response([dataset('Unindexed', { indexing_technique: null })], 1, true))
    .mockResolvedValueOnce(response([dataset('Indexed')], 2))
  const screen = await setup()
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByRole('button', { name: /^Indexed/ })).toBeInTheDocument()
  await expect
    .element(dialog.getByText('appDebug.feature.dataSet.noDataSet'))
    .not.toBeInTheDocument()
})

it('shows the empty state when the next page fails before any knowledge is selectable', async () => {
  fake.console.datasets.get
    .mockResolvedValueOnce(response([dataset('Unindexed', { indexing_technique: null })], 1, true))
    .mockRejectedValueOnce(apiError({ status: 503, message: 'datasets unavailable' }))
  const screen = await setup()
  const dialog = screen.getByRole('dialog')
  await expect.element(dialog.getByText('appDebug.feature.dataSet.noDataSet')).toBeVisible()
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.add', exact: true }))
    .toBeDisabled()
  expect(fake.console.datasets.get).toHaveBeenCalledTimes(2)
})

it('does not request knowledge until the user opens the selector', async () => {
  const screen = await setup({ initiallyOpen: false })
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  expect(fake.console.datasets.get).not.toHaveBeenCalled()
  await screen.getByRole('button', { name: 'Select knowledge' }).click()
  await expect.element(screen.getByText('appDebug.feature.dataSet.noDataSet')).toBeVisible()
  expect(fake.console.datasets.get).toHaveBeenCalledOnce()
})
