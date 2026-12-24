import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedTags } from '@/test/console/tags'
import { renderWithNuqs } from '@/test/nuqs-testing'
import { RosterToolbar } from '../roster-toolbar'

const permissions = vi.hoisted(() => ({ canCreate: true }))

vi.mock('@/features/agent-v2/permissions', () => ({
  useCanCreateAgents: () => permissions.canCreate,
}))

// The real template picker, plus a way to finish a creation without running the import flow.
vi.mock('@/features/app-creation/template-dialog', async (importOriginal) => {
  const { useState } = await import('react')
  const { default: CreateAppTemplateDialog } =
    await importOriginal<typeof import('@/features/app-creation/template-dialog')>()
  return {
    default: function MockCreateAppTemplateDialog(
      props: Parameters<typeof CreateAppTemplateDialog>[0],
    ) {
      const [isOpen, setIsOpen] = useState(Boolean(props.open))
      return (
        <>
          <CreateAppTemplateDialog
            {...props}
            onOpenChange={(nextOpen, details) => {
              setIsOpen(nextOpen)
              props.onOpenChange?.(nextOpen, details)
            }}
          />
          {(props.open ?? isOpen) && (
            <button type="button" onClick={props.onCreated}>
              Finish template creation
            </button>
          )}
        </>
      )
    },
  }
})

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    navigation: () => ({
      push: vi.fn(),
    }),
  })
})

const renderToolbar = ({
  canImport = true,
  deploymentEdition = 'CLOUD',
  publicationCounts = { drafts: 2, published: 1 },
  searchParams = '',
}: {
  canImport?: boolean
  deploymentEdition?: GetSystemFeaturesResponse['deployment_edition']
  publicationCounts?: { drafts: number; published: number }
  searchParams?: string
} = {}) => {
  const { queryClient, wrapper: ConsoleQueryProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: deploymentEdition },
  })
  seedTags(queryClient, [])
  const onImportDSL = vi.fn()

  const result = renderWithNuqs(
    <ConsoleQueryProvider>
      <RosterToolbar
        publicationCounts={publicationCounts}
        tagIds={[]}
        onTagIdsChange={vi.fn()}
        onOpenTagManagement={vi.fn()}
        onImportDSL={canImport ? onImportDSL : undefined}
      />
    </ConsoleQueryProvider>,
    { searchParams },
  )

  return { ...result, queryClient, onImportDSL }
}

describe('RosterToolbar', () => {
  beforeEach(() => {
    permissions.canCreate = true
  })

  it.each([
    { canCreate: true, canImport: false },
    { canCreate: true, canImport: true },
  ])('keeps SaaS creation actions permission-gated: %o', async (grants) => {
    const user = userEvent.setup()
    permissions.canCreate = grants.canCreate
    renderToolbar({ canImport: grants.canImport })

    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))

    expect(Boolean(screen.queryByRole('menuitem', { name: 'app.newApp.startFromBlank' }))).toBe(
      grants.canCreate,
    )
    expect(Boolean(screen.queryByRole('menuitem', { name: /app\.importApp/ }))).toBe(
      grants.canImport,
    )
    expect(Boolean(screen.queryByRole('menuitem', { name: 'app.newApp.startFromTemplate' }))).toBe(
      grants.canImport,
    )
  })

  it.each(['COMMUNITY', 'ENTERPRISE'] as const)(
    'hides Agent template creation in %s while retaining blank creation and import',
    async (deploymentEdition) => {
      const user = userEvent.setup()
      renderToolbar({ deploymentEdition })

      await user.click(screen.getByRole('button', { name: 'common.operation.create' }))

      expect(
        screen.queryByRole('menuitem', { name: 'app.newApp.startFromTemplate' }),
      ).not.toBeInTheDocument()
      expect(
        screen.getByRole('menuitem', { name: 'app.newApp.startFromBlank' }),
      ).toBeInTheDocument()
      expect(screen.getByRole('menuitem', { name: /app\.importApp/ })).toBeInTheDocument()
    },
  )

  it('opens the Agent template picker in SaaS', async () => {
    const user = userEvent.setup()
    const { queryClient } = renderToolbar()
    queryClient.setQueryData(
      consoleQuery.explore.apps.get.queryOptions({
        input: { query: { language: 'en-US' } },
      }).queryKey,
      { recommended_apps: [], categories: [] },
    )

    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
    await user.click(screen.getByRole('menuitem', { name: 'app.newApp.startFromTemplate' }))

    expect(
      await screen.findByRole('dialog', { name: 'app.newApp.startFromTemplate' }),
    ).toBeInTheDocument()
  })

  it('closes the Agent template picker once an Agent is created', async () => {
    const user = userEvent.setup()
    const { queryClient } = renderToolbar()
    queryClient.setQueryData(
      consoleQuery.explore.apps.get.queryOptions({
        input: { query: { language: 'en-US' } },
      }).queryKey,
      { recommended_apps: [], categories: [] },
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
    await user.click(screen.getByRole('menuitem', { name: 'app.newApp.startFromTemplate' }))
    const dialog = await screen.findByRole('dialog', { name: 'app.newApp.startFromTemplate' })

    // Without a bound agent the redirect lands on this roster, so the picker must close itself.
    await user.click(screen.getByRole('button', { name: 'Finish template creation', hidden: true }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
  })

  it('hides the create menu when neither action is permitted', () => {
    permissions.canCreate = false
    renderToolbar({ canImport: false })

    expect(
      screen.queryByRole('button', { name: 'common.operation.create' }),
    ).not.toBeInTheDocument()
  })

  it('opens the shared create menu for blank Agent creation and App import', async () => {
    const user = userEvent.setup()
    const { onImportDSL } = renderToolbar()

    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))

    expect(screen.getByRole('menuitem', { name: 'app.newApp.startFromBlank' })).toBeInTheDocument()
    expect(onImportDSL).not.toHaveBeenCalled()

    await user.click(screen.getByRole('menuitem', { name: /app\.importApp/ }))

    expect(onImportDSL).toHaveBeenCalledTimes(1)
  })

  it('enables roster filters and emits the selected filter', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderToolbar()

    const publishedFilter = screen.getByRole('radio', {
      name: /agentRoster\.roster\.filters\.published/,
    })
    const draftsFilter = screen.getByRole('radio', { name: /agentRoster\.roster\.filters\.drafts/ })

    expect(publishedFilter).toBeEnabled()
    expect(draftsFilter).toBeEnabled()

    await user.click(publishedFilter)

    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        queryString: '?filter=published',
      }),
    )
  })

  it('renders created-by-me filtering and emits checked state', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderToolbar()

    const createdByMeFilter = screen.getByRole('checkbox', {
      name: 'agentRoster.roster.filters.createdByMe',
    })

    expect(createdByMeFilter).toHaveAttribute('aria-checked', 'false')

    await user.click(createdByMeFilter)

    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        queryString: '?created_by_me=true',
      }),
    )
  })

  it.each([
    ['earliest_created', 'agentRoster.roster.sort.earliestCreated'],
    ['invalid', 'agentRoster.roster.sort.lastModified'],
  ])('resolves URL sort %s to its selected label', (sortBy, label) => {
    renderToolbar({ searchParams: `?sort_by=${sortBy}` })

    expect(
      screen.getByRole('combobox', { name: 'agentRoster.roster.sort.label' }),
    ).toHaveTextContent(label)
  })

  it('renders sort options and emits the selected sort strategy', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderToolbar()

    const sortSelect = screen.getByRole('combobox', { name: 'agentRoster.roster.sort.label' })

    expect(screen.getByText('agentRoster.roster.sort.lastModified')).toBeInTheDocument()

    await user.click(sortSelect)
    await user.click(
      await screen.findByRole('option', { name: 'agentRoster.roster.sort.recentlyCreated' }),
    )

    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        queryString: '?sort_by=recently_created',
      }),
    )
    expect(sortSelect).toHaveTextContent('agentRoster.roster.sort.recentlyCreated')
  })
})
