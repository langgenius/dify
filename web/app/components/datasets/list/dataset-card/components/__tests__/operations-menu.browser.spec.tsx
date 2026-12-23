import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ReactNode } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  ResourceCard,
  ResourceCardGrid,
  ResourceCardStatus,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'
import { seedDatasetCardPrefetch } from '@/test/console/datasets'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedTags } from '@/test/console/tags'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/next-navigation'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetCard from '../../index'
import OperationsMenu from '../operations-menu'

// Seed the real profile, permission, feature and tag queries instead of replacing their owners.
function createCardQueryWrapper(prefetchedDataset?: DatasetDetailWithPartialMembersResponse) {
  onTestFinished(guardUnexpectedFetch())
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    systemFeatures: { rbac_enabled: true },
    workspacePermissionKeys: [],
  })
  seedTags(queryClient, [])
  if (prefetchedDataset) seedDatasetCardPrefetch(queryClient, prefetchedDataset)
  const QueryProvider = wrapper
  const { NavigationProvider } = createTestNavigation({ url: '/datasets' })
  return function Provider({ children }: { children: ReactNode }) {
    return (
      <NavigationProvider>
        <QueryProvider>{children}</QueryProvider>
      </NavigationProvider>
    )
  }
}

it('keeps operations in the top corner over the unavailable label on keyboard focus', async () => {
  // Real CSS and native Tab navigation catch visibility-hidden triggers that happy-dom misses.
  const dataset = createDatasetFixture({
    id: 'dataset-1',
    name: 'Test Dataset',
    runtime_mode: 'general',
    embedding_available: false,
    permission_keys: [DatasetACLPermission.Edit],
  })
  const Provider = createCardQueryWrapper(dataset)
  const screen = await render(
    <Provider>
      <button type="button">Before dataset</button>
      <div className="mt-10 w-80">
        <DatasetCard onDelete={vi.fn()} dataset={dataset} />
      </div>
      <button type="button">After dataset</button>
    </Provider>,
  )

  screen.getByRole('button', { name: 'Before dataset' }).element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('link', { name: 'Test Dataset' })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  const trigger = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ })
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect
    .element(screen.getByRole('menuitem', { name: 'common.operation.edit' }))
    .toBeVisible()
  const unavailableLabel = screen.getByText('dataset.cornerLabel.unavailable')
  // The actions mask covers the label instead of pushing the trigger below it.
  expect(trigger.element().getBoundingClientRect().top).toBeLessThan(
    unavailableLabel.element().getBoundingClientRect().bottom,
  )
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('combobox', { name: /^common\.tag\.addTag/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect
    .element(screen.getByRole('button', { name: '0 common.datasetMenus.documents' }))
    .toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('button', { name: '0 dataset.appCount' })).toHaveFocus()
})

async function renderOperationsMenuScenario(embeddingAvailable: boolean) {
  // Real CSS proves hover disclosure and native Tab access, including focus restoration after closing.
  const Provider = createCardQueryWrapper()
  const openRenameModal = vi.fn()
  const dataset = {
    id: 'dataset-1',
    name: 'Test Dataset',
    runtime_mode: 'general',
    embedding_available: embeddingAvailable,
    permission_keys: [DatasetACLPermission.Edit],
  } as DatasetDetailWithPartialMembersResponse
  const screen = await render(
    <Provider>
      <button type="button">Before dataset</button>
      <ResourceCardGrid className="mt-10 w-80">
        <ResourceCard>
          <ResourceCardTitle>Dataset card</ResourceCardTitle>
          {!embeddingAvailable && (
            <ResourceCardStatus>dataset.cornerLabel.unavailable</ResourceCardStatus>
          )}
          <OperationsMenu
            dataset={dataset}
            openRenameModal={openRenameModal}
            handleExportPipeline={vi.fn()}
            onDelete={vi.fn()}
            openAccessConfig={vi.fn()}
          />
        </ResourceCard>
      </ResourceCardGrid>
      <button type="button">After dataset</button>
    </Provider>,
  )
  const trigger = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ })
  return { screen, trigger, openRenameModal }
}

type MenuScreen = Awaited<ReturnType<typeof renderOperationsMenuScenario>>['screen']
type MenuTrigger = Awaited<ReturnType<typeof renderOperationsMenuScenario>>['trigger']

async function expectHoverAndTabDisclosure(screen: MenuScreen, trigger: MenuTrigger) {
  const before = screen.getByRole('button', { name: 'Before dataset' })
  const isTriggerVisible = () => trigger.element().checkVisibility({ opacityProperty: true })
  await userEvent.hover(before)
  before.element().focus()
  await expect.poll(isTriggerVisible).toBe(false)
  await userEvent.hover(screen.getByRole('listitem', { name: 'Dataset card' }))
  await expect.poll(isTriggerVisible).toBe(true)
  await userEvent.hover(before)
  await expect.poll(isTriggerVisible).toBe(false)
  await userEvent.keyboard('{Tab}')
  await expect.poll(isTriggerVisible).toBe(true)
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toBeVisible()
}

async function expectKeyboardOpenRenameAndTabOut(
  screen: MenuScreen,
  trigger: MenuTrigger,
  openRenameModal: ReturnType<typeof vi.fn>,
) {
  const isTriggerVisible = () => trigger.element().checkVisibility({ opacityProperty: true })
  await userEvent.keyboard('{Enter}')
  const edit = screen.getByRole('menuitem', { name: 'common.operation.edit' })
  await expect.element(edit).toHaveFocus()
  await expect.poll(isTriggerVisible).toBe(true)
  await userEvent.keyboard('{Enter}')
  expect(openRenameModal).toHaveBeenCalledTimes(1)
  await expect.element(screen.getByRole('menu')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect.poll(isTriggerVisible).toBe(true)
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('button', { name: 'After dataset' })).toHaveFocus()
  await expect.poll(isTriggerVisible).toBe(false)
}

it('reveals operations on hover, keyboard focus, and while open when embedding is available', async () => {
  const { screen, trigger, openRenameModal } = await renderOperationsMenuScenario(true)
  await expectHoverAndTabDisclosure(screen, trigger)
  await expectKeyboardOpenRenameAndTabOut(screen, trigger, openRenameModal)
})

it('reveals operations over the unavailable corner label when embedding is unavailable', async () => {
  const { screen, trigger, openRenameModal } = await renderOperationsMenuScenario(false)
  await expectHoverAndTabDisclosure(screen, trigger)
  const unavailableLabel = screen.getByText('dataset.cornerLabel.unavailable')
  expect(trigger.element().getBoundingClientRect().top).toBeLessThan(
    unavailableLabel.element().getBoundingClientRect().bottom,
  )
  await expectKeyboardOpenRenameAndTabOut(screen, trigger, openRenameModal)
})
