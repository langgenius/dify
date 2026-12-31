import type {
  DatasetListItemResponse,
  KnowledgeFsUpgradeJobResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { KnowledgeUpgradeProvider } from '@/features/new-rag/upgrade/knowledge-upgrade-context'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { DatasetACLPermission } from '@/utils/permission'
import OperationsMenu from '../operations-menu'

let mockIsRbacEnabled = true
let mockDeploymentEdition: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD' = 'ENTERPRISE'

const render = (
  ui: Parameters<typeof renderWithConsoleQuery>[0],
  discovery: DatasetListItemResponse['knowledge_fs_upgrade'] = {
    can_retry: false,
    can_upgrade: true,
    job: null,
  },
) => {
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  const discoveryOptions = consoleQuery.datasets.byDatasetId.knowledgeFsUpgrades.get.queryOptions({
    input: { params: { dataset_id: TEST_DATASET_ID } },
  })
  queryClient.setQueryDefaults(discoveryOptions.queryKey, { staleTime: Infinity })
  queryClient.setQueryData(discoveryOptions.queryKey, discovery)

  return renderWithConsoleQuery(<QueryTestingAdapter>{ui}</QueryTestingAdapter>, {
    queryClient,
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: [],
    systemFeatures: {
      rbac_enabled: mockIsRbacEnabled,
      deployment_edition: mockDeploymentEdition,
    },
  })
}

describe('OperationsMenu', () => {
  const createMockDataset = (
    overrides: Partial<DatasetListItemResponse> = {},
  ): DatasetListItemResponse => ({
    ...createDatasetFixture(),
    permission_keys: [
      DatasetACLPermission.Edit,
      DatasetACLPermission.Delete,
      DatasetACLPermission.ImportExportDSL,
      DatasetACLPermission.AccessConfig,
    ],
    knowledge_fs_upgrade: {
      can_retry: false,
      can_upgrade: true,
      job: null,
    },
    ...overrides,
  })

  const defaultProps = {
    dataset: createMockDataset(),
    openRenameModal: vi.fn(),
    handleExportPipeline: vi.fn(),
    onDelete: vi.fn(),
    openAccessConfig: vi.fn(),
  }

  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    mockIsRbacEnabled = true
    mockDeploymentEdition = 'ENTERPRISE'
  })

  describe('Props', () => {
    it('should show delete option when dataset has delete ACL permission', async () => {
      const user = userEvent.setup()
      render(<OperationsMenu {...defaultProps} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.getByText('common.operation.delete')).toBeInTheDocument()
    })

    it('should hide delete option when dataset lacks delete ACL permission', async () => {
      const user = userEvent.setup()
      const dataset = createMockDataset({
        permission_keys: [DatasetACLPermission.Edit],
      })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.queryByText('common.operation.delete')).not.toBeInTheDocument()
    })

    it('should show export pipeline when runtime_mode is rag_pipeline', async () => {
      const user = userEvent.setup()
      const dataset = createMockDataset({ runtime_mode: 'rag_pipeline' })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.getByText('datasetPipeline.operations.exportPipeline')).toBeInTheDocument()
    })

    it('should hide export pipeline when runtime_mode is not rag_pipeline', async () => {
      const user = userEvent.setup()
      const dataset = createMockDataset({ runtime_mode: 'general' })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(
        screen.queryByText('datasetPipeline.operations.exportPipeline'),
      ).not.toBeInTheDocument()
    })

    it('should show resource access option when dataset has access config ACL permission', async () => {
      const user = userEvent.setup()
      const dataset = createMockDataset({
        permission_keys: [DatasetACLPermission.AccessConfig],
      })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.getByText('navigation.settings.resourceAccess')).toBeInTheDocument()
    })

    it('should hide resource access option when RBAC is disabled', async () => {
      const user = userEvent.setup()
      mockIsRbacEnabled = false
      const dataset = createMockDataset({
        permission_keys: [DatasetACLPermission.AccessConfig, DatasetACLPermission.Delete],
      })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.getByText('common.operation.delete')).toBeInTheDocument()
      expect(screen.queryByText('navigation.settings.resourceAccess')).not.toBeInTheDocument()
    })

    it('should hide resource access option on Cloud even when RBAC is enabled', async () => {
      const user = userEvent.setup()
      mockDeploymentEdition = 'CLOUD'
      const dataset = createMockDataset({
        permission_keys: [DatasetACLPermission.AccessConfig, DatasetACLPermission.Delete],
      })
      render(<OperationsMenu {...defaultProps} dataset={dataset} />)

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(screen.getByText('common.operation.delete')).toBeInTheDocument()
      expect(screen.queryByText('navigation.settings.resourceAccess')).not.toBeInTheDocument()
    })
  })

  describe('User Interactions', () => {
    it('opens the knowledge upgrade confirmation from an editable legacy card', async () => {
      const user = userEvent.setup()

      render(
        <KnowledgeUpgradeProvider onUpgradeStarted={vi.fn()}>
          <OperationsMenu {...defaultProps} />
        </KnowledgeUpgradeProvider>,
      )

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
      const upgradeItem = await screen.findByRole('menuitem', {
        name: 'knowledgeUpgrade.upgrade.menuLabel',
      })
      expect(upgradeItem).not.toHaveAttribute('aria-haspopup')
      expect(screen.getAllByRole('menu')).toHaveLength(1)
      expect(
        screen.queryByRole('menuitem', {
          name: 'knowledgeUpgrade.upgrade.guideTitle',
        }),
      ).not.toBeInTheDocument()
      await user.click(upgradeItem)

      expect(
        await screen.findByRole('alertdialog', {
          name: 'knowledgeUpgrade.upgrade.dialogTitle',
        }),
      ).toBeInTheDocument()
      expect(
        screen.getByRole('button', { name: 'knowledgeUpgrade.upgrade.start' }),
      ).toBeInTheDocument()
    })

    it('keeps an explanation entry for a blocked document source', async () => {
      const user = userEvent.setup()
      const discovery = {
        can_retry: false,
        can_upgrade: false,
        job: null,
        block_reason: 'unsupported_document_source',
        unsupported_document_sources: ['local_file'],
      } satisfies DatasetListItemResponse['knowledge_fs_upgrade']
      render(
        <KnowledgeUpgradeProvider onUpgradeStarted={vi.fn()}>
          <OperationsMenu
            {...defaultProps}
            dataset={createMockDataset({ knowledge_fs_upgrade: discovery })}
          />
        </KnowledgeUpgradeProvider>,
        discovery,
      )
      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
      await user.click(
        await screen.findByRole('menuitem', { name: 'knowledgeUpgrade.upgrade.menuLabel' }),
      )
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'knowledgeUpgrade.upgrade.unsupportedDocumentSource',
      )
      expect(screen.getByRole('button', { name: 'knowledgeUpgrade.upgrade.start' })).toBeDisabled()
    })

    it('returns focus to dataset operations after cancelling the upgrade confirmation', async () => {
      const user = userEvent.setup()

      render(
        <KnowledgeUpgradeProvider onUpgradeStarted={vi.fn()}>
          <OperationsMenu {...defaultProps} />
        </KnowledgeUpgradeProvider>,
      )

      const operationsTrigger = screen.getByRole('button', {
        name: /common\.operation\.moreActionsFor/,
      })
      await user.click(operationsTrigger)
      await user.click(
        await screen.findByRole('menuitem', { name: 'knowledgeUpgrade.upgrade.menuLabel' }),
      )
      await user.click(await screen.findByRole('button', { name: 'common.operation.cancel' }))

      await waitFor(() => expect(operationsTrigger).toHaveFocus())
    })

    it('does not offer another upgrade when the dataset summary reports completion', async () => {
      const completedJob: KnowledgeFsUpgradeJobResponse = {
        completed_documents: 10,
        completed_sources: 1,
        id: 'upgrade-1',
        new_control_space_id: 'space-1',
        old_dataset_id: defaultProps.dataset.id,
        snapshot_at: '2026-08-18T00:00:00Z',
        stage: 'completed',
        status: 'succeeded',
        total_documents: 10,
        total_sources: 1,
      }
      const user = userEvent.setup()
      render(
        <KnowledgeUpgradeProvider onUpgradeStarted={vi.fn()}>
          <OperationsMenu
            {...defaultProps}
            dataset={createMockDataset({
              knowledge_fs_upgrade: {
                block_reason: 'already_upgraded',
                can_retry: false,
                can_upgrade: false,
                job: completedJob,
              },
            })}
          />
        </KnowledgeUpgradeProvider>,
      )
      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))

      expect(
        screen.queryByRole('menuitem', { name: 'knowledgeUpgrade.upgrade.menuLabel' }),
      ).not.toBeInTheDocument()
    })

    it('should keep outside interactions available when the menu is open', async () => {
      const user = userEvent.setup()
      const onOutsideClick = vi.fn()

      render(
        <div>
          <button type="button" onClick={onOutsideClick}>
            Outside action
          </button>
          <OperationsMenu {...defaultProps} />
        </div>,
      )

      await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
      await user.click(screen.getByRole('button', { name: 'Outside action' }))

      expect(onOutsideClick).toHaveBeenCalledTimes(1)
    })
  })
})
