import type { StepByStepTourStatePatchPayload } from '@dify/contracts/api/console/onboarding/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { StepByStepTourSessionState, StepByStepTourTaskId } from '../types'
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { createRef } from 'react'
import { consoleQuery } from '@/service/console'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { createDeferred } from '@/test/deferred'
import { createStepByStepTourService } from '@/test/fixtures/onboarding'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import StepByStepTourMount from '../mount'
import { stepByStepTourChecklistMinimizedAtom, stepByStepTourSessionAtom } from '../state'
import { STEP_BY_STEP_TOUR_TARGETS } from '../target-registry'

let tourSession: StepByStepTourSessionState = {}
let checklistMinimized = false

type StepByStepTourFixtureState = StepByStepTourSessionState & {
  completedTaskIds: StepByStepTourTaskId[]
  firstWorkspaceId?: string
  manuallyDisabledWorkspaceIds: string[]
  manuallyEnabledWorkspaceIds: string[]
  minimized: boolean
  skipped: boolean
  updatedAt?: string | null
}

const mockRouterPush = vi.fn()
const mockTrackEvent = vi.hoisted(() => vi.fn())
const mockRouterReplace = vi.fn()
const setPathname = (pathname: string) => window.history.replaceState(null, '', pathname)
const mockWorkspacePermissionKeys = vi.hoisted(() => ({
  value: [
    'app.create_and_management',
    'dataset.create_and_management',
    'dataset.external.connect',
    'plugin.model_config',
    'plugin.plugin_preferences',
    'tool.manage',
    'mcp.manage',
    'api_extension.manage',
  ],
}))
const mockCurrentWorkspaceRole = vi.hoisted(() => ({
  value: 'owner' as GetWorkspacesCurrentSummaryResponse['role'],
}))
const mockEnableLearnApp = vi.hoisted(() => ({
  value: true,
}))
const mockEnableStepByStepTour = vi.hoisted(() => ({
  value: true,
}))
const mockEducationExpireNotice = vi.hoisted(() => ({
  value: false,
}))
const mockStepByStepTour = createStepByStepTourService()

const setViewportSize = ({ height, width }: { height: number; width: number }) => {
  Object.defineProperty(window, 'innerHeight', {
    configurable: true,
    value: height,
  })
  Object.defineProperty(window, 'innerWidth', {
    configurable: true,
    value: width,
  })
}

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    pathname: () => window.location.pathname,
    navigation: () => ({ push: mockRouterPush, replace: mockRouterReplace }),
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'onboarding.stepByStepTour.state.get': async () => mockStepByStepTour.state,
      'onboarding.stepByStepTour.state.patch': (input) => mockStepByStepTour.patchState(input),
    }),
  }
})

vi.mock('react-i18next', async () => {
  const actual = await vi.importActual<typeof import('react-i18next')>('react-i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')

  return {
    ...actual,
    ...createReactI18nextMock({
      'onboarding.stepByStepTour.title': 'Get to know Dify',
      'onboarding.stepByStepTour.duration': 'A quick tour — about 5 minutes',
      'onboarding.stepByStepTour.guides.integration.dataSource.description':
        'Connect external data sources so Knowledge bases can pull from them.',
      'onboarding.stepByStepTour.guides.integration.dataSource.title': 'Data Source',
      'onboarding.stepByStepTour.guides.integration.mcp.description':
        'Connect MCP servers when your apps need access to external tools and services through MCP.',
      'onboarding.stepByStepTour.guides.integration.mcp.title': 'MCP',
      'onboarding.stepByStepTour.guides.integration.modelProvider.description':
        'Manage or install model providers here, set up model credentials, and check your Message Credits.',
      'onboarding.stepByStepTour.guides.integration.modelProvider.title': 'Model Provider',
      'onboarding.stepByStepTour.guides.integration.limitedAccess.dataSource.description':
        'Connect data sources here so Knowledge can bring in content from Drive, Notion, GitHub, Firecrawl, and more. Setup may require admin access.',
      'onboarding.stepByStepTour.guides.integration.limitedAccess.mcp.description':
        'View connected MCP servers that expose external tools and services to apps. Adding or editing servers requires the right workspace permission.',
      'onboarding.stepByStepTour.guides.integration.limitedAccess.modelProvider.description':
        'View model providers here, check model credentials, and see Message Credits. Installing or changing providers requires admin permission.',
      'onboarding.stepByStepTour.guides.integration.limitedAccess.toolPlugin.description':
        'Browse installed tools and marketplace plugins that apps can call during execution. Ask an admin if you need to install or configure one.',
      'onboarding.stepByStepTour.guides.integration.limitedAccess.trigger.description':
        'View triggers that turn third-party events into app inputs. Creating or managing triggers requires permission from your Workspace Owner or Admin.',
      'onboarding.stepByStepTour.guides.integration.toolPlugin.description':
        'Manage built-in tools and marketplace plugins that apps can call during execution.',
      'onboarding.stepByStepTour.guides.integration.toolPlugin.title': 'Tool Plugin',
      'onboarding.stepByStepTour.guides.integration.trigger.description':
        'Convert third-party events into inputs your apps can act on.',
      'onboarding.stepByStepTour.guides.integration.trigger.title': 'Trigger',
      'onboarding.stepByStepTour.guides.integration.updateSettings.description':
        'Configure how integrations update automatically, including the update mode, scheduled time, and which integrations are included.',
      'onboarding.stepByStepTour.guides.integration.updateSettings.title': 'Update Settings',
      'onboarding.stepByStepTour.guides.home.create.description': 'Click here to make it yours',
      'onboarding.stepByStepTour.guides.home.noCreate.description':
        'You can review lessons and see how Dify works here. Creating an app from a lesson requires a workspace where you have create permission, or help from an admin.',
      'onboarding.stepByStepTour.guides.home.noCreate.title': 'Browse Learn Dify',
      'onboarding.stepByStepTour.guides.home.pick.description':
        'Pick a lesson to see how it works.',
      'onboarding.stepByStepTour.guides.knowledge.empty.connect.description':
        'Already have a knowledge base elsewhere? Connect it via API — no data migration needed.',
      'onboarding.stepByStepTour.guides.knowledge.empty.connect.title':
        'Connect to an external knowledge base',
      'onboarding.stepByStepTour.guides.knowledge.empty.create.description':
        'Fastest way to get going. Upload documents and Dify handles chunking, indexing, and embedding for you. You can switch to custom anytime.',
      'onboarding.stepByStepTour.guides.knowledge.empty.create.title':
        'Create a ready-to-use knowledge base',
      'onboarding.stepByStepTour.guides.knowledge.empty.pipeline.description':
        'Define your own chunking, cleanup, and indexing flow when you need finer control over how documents become searchable.',
      'onboarding.stepByStepTour.guides.knowledge.empty.pipeline.title':
        'Build a custom knowledge base',
      'onboarding.stepByStepTour.guides.knowledge.withDatasets.create.description':
        'Use Create to add a new knowledge base — start ready-to-use, build a custom one from your documents, or connect to an external knowledge base.',
      'onboarding.stepByStepTour.guides.knowledge.withDatasets.create.title':
        'Create a new knowledge base',
      'onboarding.stepByStepTour.guides.knowledge.withDatasets.manage.description':
        'Tap any knowledge base to open its document management page — update documents, retrieval settings, and access from there.',
      'onboarding.stepByStepTour.guides.knowledge.withDatasets.manage.title':
        'Open and manage each knowledge base',
      'onboarding.stepByStepTour.guides.primaryActionLabel': 'Got it',
      'onboarding.stepByStepTour.guides.studio.empty.dsl.description':
        'Got a Dify DSL file? Import it here to restore an app you have shared or backed up.',
      'onboarding.stepByStepTour.guides.studio.empty.dsl.title': 'Import a DSL file',
      'onboarding.stepByStepTour.guides.studio.empty.learnDify.description':
        'New to Dify? Walk through a guided lesson first.',
      'onboarding.stepByStepTour.guides.studio.empty.learnDify.title': 'Or start with Learn Dify',
      'onboarding.stepByStepTour.guides.studio.empty.template.description':
        'Browse Dify templates and pick one that matches what you want to build.',
      'onboarding.stepByStepTour.guides.studio.empty.template.title': 'Create from a template',
      'onboarding.stepByStepTour.guides.studio.empty.workflow.description':
        'Start a workflow that runs once and finishes.',
      'onboarding.stepByStepTour.guides.studio.empty.workflow.title': 'Create a workflow',
      'onboarding.stepByStepTour.guides.studio.noCreate.empty.description':
        'You can view apps in this workspace, but there are no apps here yet. To create or edit apps, switch workspaces or ask your Workspace Owner or Admin for access.',
      'onboarding.stepByStepTour.guides.studio.noCreate.empty.title': 'No apps to view yet',
      'onboarding.stepByStepTour.guides.studio.noCreate.withApps.description':
        'You can browse apps in this workspace, but creating or editing apps requires permission. Switch to a workspace where you have access, or contact your Workspace Owner or Admin.',
      'onboarding.stepByStepTour.guides.studio.noCreate.withApps.title':
        'Studio is view-only for you',
      'onboarding.stepByStepTour.guides.studio.withApps.create.description':
        'Use Create to add a new app — pick from a template, start from blank, or import a DSL file.',
      'onboarding.stepByStepTour.guides.studio.withApps.create.title': 'Create a new app',
      'onboarding.stepByStepTour.guides.studio.withApps.manage.description':
        'Tap any app to open its orchestration page — edit prompts, models, and logic, or manage its settings from there.',
      'onboarding.stepByStepTour.guides.studio.withApps.manage.title': 'Open and manage each app',
      'onboarding.stepByStepTour.skip': 'Skip tour',
      'onboarding.stepByStepTour.skipRecovery.dismiss': 'Got it',
      'onboarding.stepByStepTour.skipRecovery.label': 'Step-by-step Tour recovery tip',
      'onboarding.stepByStepTour.skipRecovery.message':
        'Tour hidden. Turn it back on anytime in Help → Step-by-step Tour.',
      'onboarding.stepByStepTour.completion.description':
        'You’ve seen the essentials. Time to build something.',
      'onboarding.stepByStepTour.completion.dismiss': 'Dismiss',
      'onboarding.stepByStepTour.completion.label': 'Step-by-step Tour completed',
      'onboarding.stepByStepTour.completion.title': 'You’re all set',
      'onboarding.stepByStepTour.minimize': 'Minimize tour',
      'onboarding.stepByStepTour.learnMore': 'Learn more',
      'onboarding.stepByStepTour.markTaskComplete': 'Mark {{title}} complete',
      'onboarding.stepByStepTour.markTaskIncomplete': 'Mark {{title}} incomplete',
      'onboarding.stepByStepTour.progressAriaValueText':
        '{{completed}} of {{total}} steps completed',
      'onboarding.stepByStepTour.stepLabel': '{{current}} of {{total}}',
      'onboarding.stepByStepTour.tasks.home.title': 'Try a Learn Dify lesson',
      'onboarding.stepByStepTour.tasks.home.description':
        'Open a hands-on lesson from Learn Dify to see Dify in action.',
      'onboarding.stepByStepTour.tasks.home.noCreate.title': 'Browse Learn Dify',
      'onboarding.stepByStepTour.tasks.home.noCreate.description':
        'You can review lessons and see how Dify works here. Creating an app from a lesson requires a workspace where you have create permission, or help from an admin.',
      'onboarding.stepByStepTour.tasks.home.primaryActionLabel': 'Show me',
      'onboarding.stepByStepTour.tasks.studio.title': 'Manage your apps in Studio',
      'onboarding.stepByStepTour.tasks.studio.description':
        'All your apps live in Studio — edit, organize, and publish them here.',
      'onboarding.stepByStepTour.tasks.studio.noCreate.title': 'Find your apps in Studio',
      'onboarding.stepByStepTour.tasks.studio.noCreate.description':
        'You can browse apps in this workspace, but creating or editing apps requires permission. Switch to a workspace where you have access, or contact your Workspace Owner or Admin.',
      'onboarding.stepByStepTour.tasks.studio.primaryActionLabel': 'Take a look',
      'onboarding.stepByStepTour.tasks.knowledge.title': 'Add your own data',
      'onboarding.stepByStepTour.tasks.knowledge.description':
        'Build a knowledge base so your apps answer from your documents.',
      'onboarding.stepByStepTour.tasks.knowledge.noPermission.title': 'Knowledge needs permission',
      'onboarding.stepByStepTour.tasks.knowledge.noPermission.description':
        'To create or manage knowledge bases, switch to a workspace where you have access or contact your admin.',
      'onboarding.stepByStepTour.tasks.knowledge.noPermission.primaryActionLabel': 'Got it',
      'onboarding.stepByStepTour.tasks.knowledge.primaryActionLabel': 'Take a look',
      'onboarding.stepByStepTour.tasks.integration.title': 'Explore integrations',
      'onboarding.stepByStepTour.tasks.integration.description':
        'Models, tools, data sources & more — explore what you can connect.',
      'onboarding.stepByStepTour.tasks.integration.noPermission.title': 'Explore Integrations',
      'onboarding.stepByStepTour.tasks.integration.noPermission.description':
        'Browse models, tools, and data sources, and see how they are managed.',
      'onboarding.stepByStepTour.tasks.integration.primaryActionLabel': 'Take a look',
    }),
  }
})

vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: mockTrackEvent,
}))

type TestRect = {
  height: number
  left: number
  top: number
  width: number
}

const createTourElement = (
  dataAttributeName: 'stepByStepTourHighlightPart' | 'stepByStepTourTarget',
  targetName: string,
  rect: TestRect,
) => {
  const target = document.createElement('div')
  target.dataset[dataAttributeName] = targetName
  target.getBoundingClientRect = () => ({
    bottom: rect.top + rect.height,
    height: rect.height,
    left: rect.left,
    right: rect.left + rect.width,
    top: rect.top,
    width: rect.width,
    x: rect.left,
    y: rect.top,
    toJSON: () => ({}),
  })
  document.body.appendChild(target)
  return target
}

const createTourTarget = (targetName: string, top = 114, rect?: Partial<TestRect>) =>
  createTourElement('stepByStepTourTarget', targetName, {
    height: 64,
    left: 472,
    top,
    width: 1012,
    ...rect,
  })

const createTourHighlightPart = (targetName: string, rect: TestRect) =>
  createTourElement('stepByStepTourHighlightPart', targetName, rect)

const setStepByStepTourTestState = (state: Partial<StepByStepTourFixtureState>) => {
  mockStepByStepTour.setState({
    completed_task_ids: state.completedTaskIds,
    first_workspace_id: state.firstWorkspaceId,
    manually_disabled_workspace_ids: state.manuallyDisabledWorkspaceIds,
    manually_enabled_workspace_ids: state.manuallyEnabledWorkspaceIds,
    skipped: state.skipped,
    updated_at: state.updatedAt,
  })
  tourSession = {
    activeGuideGroup: state.activeGuideGroup,
    activeGuideIndex: state.activeGuideIndex,
    activeGuideIndexes: state.activeGuideIndexes,
    activeTaskId: state.activeTaskId,
  }
  checklistMinimized = state.minimized ?? false
}

const renderStepByStepTourMount = (searchParams = '', container?: HTMLElement) => {
  const recoveryAnchorRef = createRef<HTMLButtonElement>()
  const { queryClient } = createConsoleQueryWrapper({
    currentWorkspace: {
      id: TEST_WORKSPACE_ID,
      name: 'Solar Studio',
      role: mockCurrentWorkspaceRole.value,
    },
    workspacePermissionKeys: mockWorkspacePermissionKeys.value,
    accountProfile: { id: 'user-1', timezone: 'UTC' },
    features: { education: { enabled: mockEducationExpireNotice.value } },
    educationStatus: { allow_refresh: mockEducationExpireNotice.value, expire_at: 1 },
    systemFeatures: {
      deployment_edition: 'CLOUD',
      enable_learn_app: mockEnableLearnApp.value,
      enable_step_by_step_tour: mockEnableStepByStepTour.value,
    },
  })
  queryClient.setQueryData(
    consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
    mockStepByStepTour.state,
  )
  const jotaiStore = createStore()
  jotaiStore.set(queryClientAtom, queryClient)
  jotaiStore.set(stepByStepTourSessionAtom, tourSession)
  jotaiStore.set(stepByStepTourChecklistMinimizedAtom, checklistMinimized)
  const { wrapper } = createNuqsTestWrapper({ searchParams })

  const view = render(
    <JotaiProvider store={jotaiStore}>
      <QueryClientProvider client={queryClient}>
        <div>
          <StepByStepTourMount recoveryAnchorRef={recoveryAnchorRef} />
          <button ref={recoveryAnchorRef} type="button">
            Open help menu
          </button>
        </div>
      </QueryClientProvider>
    </JotaiProvider>,
    { wrapper, container },
  )
  return { ...view, queryClient }
}

const expectStepByStepTourPatch = async (body: StepByStepTourStatePatchPayload) => {
  await waitFor(() => {
    expect(mockStepByStepTour.patchState.mock.calls.at(-1)?.[0]).toEqual({ body })
  })
}

let user: ReturnType<typeof userEvent.setup>

const originalViewport = { width: window.innerWidth, height: window.innerHeight }

const guideDialogName = (title: string) => (name: string) =>
  /^\d+ of \d+ /.test(name) && name.endsWith(` ${title}`)

describe('StepByStepTourMount', () => {
  beforeEach(() => {
    user = userEvent.setup()
    vi.clearAllMocks()
    mockWorkspacePermissionKeys.value = [
      'app.create_and_management',
      'dataset.create_and_management',
      'dataset.external.connect',
      'plugin.model_config',
      'plugin.plugin_preferences',
      'tool.manage',
      'mcp.manage',
      'api_extension.manage',
    ]
    mockCurrentWorkspaceRole.value = 'owner'
    mockEnableLearnApp.value = true
    mockEnableStepByStepTour.value = true
    mockEducationExpireNotice.value = false
    setPathname('/apps')
    localStorage.clear()
    mockStepByStepTour.reset()
    tourSession = {}
    setViewportSize({ height: 768, width: 1024 })
    vi.stubGlobal(
      'ResizeObserver',
      class ResizeObserver {
        constructor(_callback: ResizeObserverCallback) {}
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    setViewportSize(originalViewport)
  })

  it('does not render the checklist when the Step-by-step Tour feature is disabled', async () => {
    mockEnableStepByStepTour.value = false

    renderStepByStepTourMount()

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    })
  })

  it('keeps existing accounts hidden by default without a first workspace or manual enable', async () => {
    mockStepByStepTour.setState({
      first_workspace_id: null,
      manually_enabled_workspace_ids: [],
      manually_disabled_workspace_ids: [],
      completed_task_ids: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    })
  })

  it('hides the checklist and shows a dismissible recovery hint after Skip', async () => {
    renderStepByStepTourMount()

    await user.click(await screen.findByRole('button', { name: 'Skip tour' }))

    await waitFor(() => {
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    })
    expect(
      screen.getByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Tour hidden. Turn it back on anytime in Help → Step-by-step Tour.'),
    ).toBeInTheDocument()
    await expectStepByStepTourPatch({ action: 'skip' })

    const dismissButton = screen.getByRole('button', { name: 'Got it' })
    await waitFor(() => {
      expect(dismissButton).toHaveFocus()
    })

    await user.click(dismissButton)

    expect(
      screen.queryByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open help menu' })).toHaveFocus()
  })

  it('returns keyboard focus to Help after dismissing the recovery hint with Escape', async () => {
    renderStepByStepTourMount()

    await user.click(await screen.findByRole('button', { name: 'Skip tour' }))
    await screen.findByRole('dialog', { name: 'Step-by-step Tour recovery tip' })

    await user.keyboard('{Escape}')

    expect(
      screen.queryByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open help menu' })).toHaveFocus()
  })

  it('restores the checklist after Skip fails and allows retry', async () => {
    const deferred = createDeferred<Awaited<ReturnType<typeof mockStepByStepTour.patchState>>>()
    mockStepByStepTour.patchState.mockImplementationOnce(() => deferred.promise)
    renderStepByStepTourMount()

    await user.click(await screen.findByRole('button', { name: 'Skip tour' }))

    await waitFor(() => {
      expect(mockStepByStepTour.patchState).toHaveBeenCalledTimes(1)
      expect(
        screen.getByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
      ).toBeInTheDocument()
    })
    deferred.reject(new Error('patch failed'))

    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
      expect(
        screen.queryByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
      ).not.toBeInTheDocument()
    })
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'step_tour',
      expect.objectContaining({ action: 'tour_skipped' }),
    )

    await user.click(screen.getByRole('button', { name: 'Skip tour' }))

    await waitFor(() => {
      expect(mockStepByStepTour.patchState).toHaveBeenCalledTimes(2)
      expect(
        screen.getByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
      ).toBeInTheDocument()
    })
  })

  it('shows a dismissible completion prompt at the bottom of the checklist after all tasks are complete', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge', 'integration'],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    expect(
      await screen.findByRole('region', { name: 'Step-by-step Tour completed' }),
    ).toBeInTheDocument()
    expect(screen.getByText('You’re all set')).toBeInTheDocument()
    expect(
      screen.getByText('You’ve seen the essentials. Time to build something.'),
    ).toBeInTheDocument()

    const dismissButton = screen.getByRole('button', { name: 'Dismiss' })
    expect(dismissButton).toHaveAccessibleDescription(
      'You’re all set You’ve seen the essentials. Time to build something.',
    )
    // Page load leaves focus with the page.
    await act(() => new Promise((resolve) => requestAnimationFrame(resolve)))
    expect(dismissButton).not.toHaveFocus()
    await user.click(dismissButton)

    await waitFor(() => {
      expect(
        screen.queryByRole('region', { name: 'Step-by-step Tour completed' }),
      ).not.toBeInTheDocument()
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    })
    await expectStepByStepTourPatch({ action: 'skip' })
  })

  it('uses a three-step checklist when Learn Dify is disabled', async () => {
    mockEnableLearnApp.value = false
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    expect(screen.queryByText('Try a Learn Dify lesson')).not.toBeInTheDocument()
    expect(screen.getByText('Manage your apps in Studio')).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuemax', '3')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0')

    await user.click(screen.getAllByRole('button', { name: 'Take a look' })[0]!)

    expect(mockRouterPush).toHaveBeenCalledWith('/apps')
    expect(mockStepByStepTour.patchState).not.toHaveBeenCalled()
  })

  it('treats the three-step tour as complete when Learn Dify is disabled', async () => {
    mockEnableLearnApp.value = false
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['studio', 'knowledge', 'integration'],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(
      await screen.findByRole('region', { name: 'Step-by-step Tour completed' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuemax', '3')
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '3')
    expect(screen.queryByText('Try a Learn Dify lesson')).not.toBeInTheDocument()
  })

  it('keeps the checklist minimized for the session only', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    const { unmount } = renderStepByStepTourMount()

    await user.click(await screen.findByRole('button', { name: 'Minimize tour' }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('button', { name: /^Get to know Dify/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    )

    // A new session, like a reload, starts with the checklist expanded again.
    unmount()
    renderStepByStepTourMount()

    expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
  })

  it('exposes dialog semantics and returns focus after minimizing with the keyboard', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(
      await screen.findByRole('dialog', {
        name: 'Get to know Dify',
        description: 'A quick tour — about 5 minutes',
      }),
    ).toBeInTheDocument()

    const minimizeButton = await screen.findByRole('button', { name: 'Minimize tour' })
    await act(() => new Promise((resolve) => requestAnimationFrame(resolve)))
    expect(minimizeButton).not.toHaveFocus()
    act(() => minimizeButton.focus())
    await user.keyboard('{Enter}')

    const restoreButton = await screen.findByRole('button', { name: /^Get to know Dify/ })

    await waitFor(() => {
      expect(restoreButton).toHaveFocus()
    })
    expect(screen.getAllByRole('button', { name: /^Get to know Dify/ })).toHaveLength(1)
  })

  it('keeps the expanded checklist open after an outside pointer interaction', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    const dialog = await screen.findByRole('dialog', { name: 'Get to know Dify' })
    await user.click(document.body)

    expect(dialog).toBeInTheDocument()
  })

  it('shows the completion prompt expanded even when the checklist is minimized', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge', 'integration'],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(
      await screen.findByRole('region', { name: 'Step-by-step Tour completed' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Get to know Dify/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })

  it.each([true, false])(
    'defers completion from a background refetch until the active dialog closes (minimized=%s)',
    async (minimized) => {
      setStepByStepTourTestState({
        manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
        minimized,
        completedTaskIds: ['home', 'studio', 'knowledge'],
      })
      const { queryClient } = renderStepByStepTourMount()
      if (minimized) await screen.findByRole('button', { name: /^Get to know Dify/ })
      else await screen.findByRole('dialog', { name: 'Get to know Dify' })
      render(
        <Dialog>
          <DialogTrigger>Open editor</DialogTrigger>
          <DialogContent>
            <DialogTitle>Editor</DialogTitle>
            <input aria-label="Editor field" />
          </DialogContent>
        </Dialog>,
      )
      await user.click(screen.getByRole('button', { name: 'Open editor' }))
      const field = await screen.findByRole('textbox', { name: 'Editor field' })
      await waitFor(() => expect(field).toHaveFocus())

      mockStepByStepTour.setState({
        ...mockStepByStepTour.state,
        completed_task_ids: ['home', 'studio', 'knowledge', 'integration'],
      })
      await act(() =>
        queryClient.invalidateQueries({
          queryKey: consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
        }),
      )
      await waitFor(() => expect(screen.queryAllByText('3/4')).toHaveLength(0))
      expect(screen.queryByRole('button', { name: 'Dismiss' })).not.toBeInTheDocument()
      expect(field).toHaveFocus()
      await user.keyboard('{Escape}')
      const dismiss = await screen.findByRole('button', { name: 'Dismiss' })
      // A background completion leaves focus where the closing dialog returns it.
      await waitFor(() => expect(screen.getByRole('button', { name: 'Open editor' })).toHaveFocus())
      await act(() => new Promise((resolve) => requestAnimationFrame(resolve)))
      expect(dismiss).not.toHaveFocus()
    },
  )

  it('leaves focus in the page when a background refetch completes the tour', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge'],
    })
    const { queryClient } = renderStepByStepTourMount()
    render(<input aria-label="App name" />)
    await screen.findByRole('dialog', { name: 'Get to know Dify' })
    const field = screen.getByRole('textbox', { name: 'App name' })
    await user.click(field)

    mockStepByStepTour.setState({
      ...mockStepByStepTour.state,
      completed_task_ids: ['home', 'studio', 'knowledge', 'integration'],
    })
    await act(() =>
      queryClient.invalidateQueries({
        queryKey: consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
      }),
    )

    const dismiss = await screen.findByRole('button', { name: 'Dismiss' })
    await act(() => new Promise((resolve) => requestAnimationFrame(resolve)))
    expect(dismiss).not.toHaveFocus()
    expect(field).toHaveFocus()
  })

  it('moves focus to Dismiss when completion removes the focused checklist control', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge'],
    })
    const { queryClient } = renderStepByStepTourMount()
    const minimize = await screen.findByRole('button', { name: 'Minimize tour' })
    act(() => minimize.focus())
    expect(minimize).toHaveFocus()

    mockStepByStepTour.setState({
      ...mockStepByStepTour.state,
      completed_task_ids: ['home', 'studio', 'knowledge', 'integration'],
    })
    await act(() =>
      queryClient.invalidateQueries({
        queryKey: consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
      }),
    )

    await waitFor(() => expect(screen.getByRole('button', { name: 'Dismiss' })).toHaveFocus())
  })

  it('keeps the checklist open when Escape is pressed elsewhere on the page', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })
    const search = document.createElement('input')
    search.setAttribute('aria-label', 'Search apps')
    document.body.appendChild(search)

    try {
      renderStepByStepTourMount()

      await screen.findByRole('button', { name: 'Minimize tour' })
      await user.click(search)
      await user.keyboard('{Escape}')

      expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    } finally {
      search.remove()
    }
  })

  it('minimizes the checklist when Tab moves past it', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    const checklist = await screen.findByRole('dialog', { name: 'Get to know Dify' })
    const tabbables = checklist.querySelectorAll<HTMLElement>('button:not(:disabled), a[href]')
    tabbables[tabbables.length - 1]!.focus()

    await user.tab()

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('button', { name: /^Get to know Dify/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })

  it('minimizes the checklist with Escape and returns focus to its trigger', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    act(() => screen.getByRole('button', { name: 'Minimize tour' }).focus())
    await user.keyboard('{Escape}')

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument(),
    )
    const pill = screen.getByRole('button', { name: /^Get to know Dify/ })
    expect(pill).toHaveFocus()
    // Reopening from the pill is the user's own action, so focus moves into the checklist.
    await user.click(pill)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Minimize tour' })).toHaveFocus())
  })

  it.each([false, true])(
    'hides the expanded checklist while a dialog is open (completed=%s)',
    async (completed) => {
      setStepByStepTourTestState({
        manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
        manuallyDisabledWorkspaceIds: [],
        minimized: false,
        completedTaskIds: completed ? ['home', 'studio', 'knowledge', 'integration'] : [],
        skipped: false,
      })

      renderStepByStepTourMount()

      const checklist = await screen.findByRole('dialog', { name: 'Get to know Dify' })
      render(
        <Dialog>
          <DialogTrigger>Open editor</DialogTrigger>
          <DialogContent>
            <DialogTitle>Editor</DialogTitle>
          </DialogContent>
        </Dialog>,
      )
      await user.click(screen.getByRole('button', { name: 'Open editor' }))
      expect(await screen.findByRole('dialog', { name: 'Editor' })).toBeInTheDocument()
      expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Dismiss' })).not.toBeInTheDocument()
      await user.keyboard('{Escape}')
      expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBe(checklist)
      await waitFor(() => expect(screen.getByRole('button', { name: 'Open editor' })).toHaveFocus())
    },
  )

  it('waits for an already open dialog before showing a late-mounted checklist', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })
    const host = document.createElement('div')
    document.body.append(host)
    render(
      <Dialog defaultOpen>
        <DialogContent>
          <DialogTitle>Editor</DialogTitle>
        </DialogContent>
      </Dialog>,
    )
    await screen.findByRole('dialog', { name: 'Editor' })
    renderStepByStepTourMount('', host)
    await screen.findByText('Open help menu')
    expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
  })

  it('keeps the minimized tour entry available while a blocking modal is open', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    const pill = await screen.findByRole('button', { name: /^Get to know Dify/ })
    render(
      <Dialog>
        <DialogTrigger>Open editor</DialogTrigger>
        <DialogContent>
          <DialogTitle>Editor</DialogTitle>
        </DialogContent>
      </Dialog>,
    )
    await user.click(screen.getByRole('button', { name: 'Open editor' }))
    expect(await screen.findByRole('dialog', { name: 'Editor' })).toBeInTheDocument()
    expect(pill).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'Get to know Dify' })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(await screen.findByRole('button', { name: /^Get to know Dify/ })).toBe(pill)
  })

  it('starts the integration guide instead of immediately completing the task', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })

    renderStepByStepTourMount()

    await user.click(await screen.findByRole('button', { name: 'Take a look' }))

    expect(mockRouterPush).toHaveBeenCalledWith('/integrations/model-provider')
    expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
      action: 'task_started',
      permission_variant: 'full',
      task_id: 'integration',
    })
  })

  it('adds the Update Settings guide once plugin preference permission loads after the task starts', async () => {
    setPathname('/integrations/model-provider')
    mockWorkspacePermissionKeys.value = mockWorkspacePermissionKeys.value.filter(
      (key) => key !== 'plugin.plugin_preferences',
    )
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderNav)

    try {
      const { queryClient } = renderStepByStepTourMount()

      await user.click(await screen.findByRole('button', { name: 'Take a look' }))
      expect(await screen.findByText('1 of 5')).toBeInTheDocument()

      seedWorkspacePermissionsQuery(queryClient, [
        ...mockWorkspacePermissionKeys.value,
        'plugin.plugin_preferences',
      ])

      expect(await screen.findByText('1 of 6')).toBeInTheDocument()
    } finally {
      target.remove()
    }
  })

  it('uses limited access integration guides when the workspace cannot manage integrations', async () => {
    mockCurrentWorkspaceRole.value = 'normal'
    mockWorkspacePermissionKeys.value = [
      'api_extension.manage',
      'plugin.install',
      'credential.use',
      'app_library.access',
    ]
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const targets = [
      STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationMcpNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationTriggerNav,
    ].map((targetName, index) =>
      createTourTarget(targetName, 80 + index * 8, {
        height: 40,
        left: 0,
        width: 200,
      }),
    )

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByText(
          'Browse models, tools, and data sources, and see how they are managed.',
        ),
      ).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Take a look' }))

      expect(mockRouterPush).toHaveBeenCalledWith('/integrations/model-provider')
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Model Provider') }),
      ).toBeInTheDocument()
      expect(screen.getByText('1 of 5')).toBeInTheDocument()
      expect(
        screen.getByText(
          'View model providers here, check model credentials, and see Message Credits. Installing or changing providers requires admin permission.',
        ),
      ).toBeInTheDocument()
    } finally {
      targets.forEach((target) => target.remove())
    }
  })

  it('focuses Dismiss after completing Knowledge as the final task without permission', async () => {
    mockWorkspacePermissionKeys.value = ['app.create_and_management']
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home', 'studio', 'integration'],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(await screen.findByText('Knowledge needs permission')).toBeInTheDocument()
    expect(screen.queryByText('RESTRICTED')).not.toBeInTheDocument()
    expect(
      screen.getByText(
        'To create or manage knowledge bases, switch to a workspace where you have access or contact your admin.',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Mark Knowledge needs permission complete' }),
    ).toHaveAttribute('aria-disabled', 'true')
    expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
      action: 'permission_fallback_shown',
      permission_variant: 'no_knowledge_permission',
      task_id: 'knowledge',
    })

    await user.click(screen.getByRole('button', { name: 'Got it' }))

    await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'knowledge' })
    const dismissButton = await screen.findByRole('button', { name: 'Dismiss' })
    await waitFor(() => {
      expect(dismissButton).toHaveFocus()
    })
    expect(mockRouterPush).not.toHaveBeenCalled()
  })

  it('starts the home guide against the Learn Dify target', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.home, 120, {
      height: 180,
      left: 40,
      width: 360,
    })

    try {
      renderStepByStepTourMount()

      await user.click(await screen.findByRole('button', { name: 'Show me' }))

      expect(mockRouterPush).toHaveBeenCalledWith('/')
      expect(
        await screen.findByRole('dialog', {
          name: guideDialogName('Pick a lesson to see how it works.'),
        }),
      ).toBeInTheDocument()
      expect(screen.queryByText('Try a Learn Dify lesson')).not.toBeInTheDocument()
      expect(screen.getByText('1 of 2')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Got it' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Show me' })).not.toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Learn more' })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Skip tour' })).toBeInTheDocument()
    } finally {
      target.remove()
    }
  })

  it('opens the coachmark once its target scrolls into view and then follows it', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })
    const rect = { height: 180, left: 40, top: 900, width: 360 }
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.home, rect.top, rect)
    target.getBoundingClientRect = () => DOMRect.fromRect({ ...rect, x: rect.left, y: rect.top })
    const scrollIntoView = vi.fn()
    target.scrollIntoView = scrollIntoView

    try {
      renderStepByStepTourMount()

      await user.click(await screen.findByRole('button', { name: 'Show me' }))

      await waitFor(() => expect(scrollIntoView).toHaveBeenCalled())
      expect(
        screen.queryByRole('dialog', {
          name: guideDialogName('Pick a lesson to see how it works.'),
        }),
      ).not.toBeInTheDocument()

      rect.top = 120
      fireEvent.scroll(window)

      const coachmark = await screen.findByRole('dialog', {
        name: guideDialogName('Pick a lesson to see how it works.'),
      })
      await waitFor(() => expect(coachmark).toHaveFocus())

      rect.top = 900
      fireEvent.scroll(window)

      await waitFor(() =>
        expect(
          (
            document.querySelector('[style*="--coachmark-top"]') as HTMLElement
          ).style.getPropertyValue('--coachmark-top'),
        ).toBe('900px'),
      )
      expect(coachmark).toBeInTheDocument()
    } finally {
      target.remove()
    }
  })

  it('uses no-create Learn Dify copy when the workspace cannot create apps', async () => {
    mockWorkspacePermissionKeys.value = []
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.home, 120, {
      height: 180,
      left: 40,
      width: 360,
    })

    try {
      renderStepByStepTourMount()

      expect(await screen.findByText('Browse Learn Dify')).toBeInTheDocument()
      expect(
        screen.getByText(
          'You can review lessons and see how Dify works here. Creating an app from a lesson requires a workspace where you have create permission, or help from an admin.',
        ),
      ).toBeInTheDocument()
      await user.click(await screen.findByRole('button', { name: 'Show me' }))

      expect(mockRouterPush).toHaveBeenCalledWith('/')
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Browse Learn Dify') }),
      ).toBeInTheDocument()
      expect(
        screen.getByText(
          'You can review lessons and see how Dify works here. Creating an app from a lesson requires a workspace where you have create permission, or help from an admin.',
        ),
      ).toBeInTheDocument()
      expect(screen.getByText('1 of 1')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Skip tour' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Got it' })).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Got it' }))
      await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'home' })
      expect(await screen.findByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
    } finally {
      target.remove()
    }
  })

  it('only allows users to uncomplete tasks from the checklist status control', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: ['home'],
      skipped: false,
    })

    renderStepByStepTourMount()

    const completeStudioButton = await screen.findByRole('button', {
      name: 'Mark Manage your apps in Studio complete',
    })
    expect(completeStudioButton).toHaveAttribute('aria-disabled', 'true')

    await user.click(completeStudioButton)

    expect(mockStepByStepTour.patchState).not.toHaveBeenCalled()

    await user.click(
      screen.getByRole('button', { name: 'Mark Try a Learn Dify lesson incomplete' }),
    )

    await expectStepByStepTourPatch({ action: 'uncomplete_task', task_id: 'home' })
    await waitFor(() =>
      expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0'),
    )
    const reopenedHomeButton = screen.getByRole('button', {
      name: 'Mark Try a Learn Dify lesson complete',
    })
    expect(reopenedHomeButton).toHaveAttribute('aria-disabled', 'true')
    expect(reopenedHomeButton).toBeEnabled()
    expect(reopenedHomeButton).toHaveFocus()
  })

  it('does not allow manually completing externally completed tasks from the checklist', async () => {
    setStepByStepTourTestState({
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: false,
      completedTaskIds: [],
      skipped: false,
    })

    renderStepByStepTourMount()

    const completeHomeButton = await screen.findByRole('button', {
      name: 'Mark Try a Learn Dify lesson complete',
    })
    expect(completeHomeButton).toHaveAttribute('aria-disabled', 'true')

    await user.click(completeHomeButton)

    expect(mockStepByStepTour.patchState).not.toHaveBeenCalled()
  })

  it('walks through Integration guides and syncs the Integrations section route', async () => {
    setPathname('/integrations/model-provider')
    mockRouterReplace.mockImplementation(setPathname)
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 0,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const targets = [
      STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationMcpNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationTriggerNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationUpdateSettings,
    ].map((targetName, index) => createTourTarget(targetName, 96 + index * 8))

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Model Provider') }),
      ).toBeInTheDocument()
      // A blocked step traps focus in the coachmark and hides the page behind it.
      expect(screen.queryByRole('button', { name: /^Get to know Dify/ })).not.toBeInTheDocument()
      const minimizedTourButton = screen.getByText('Get to know Dify').closest('button')
      expect(minimizedTourButton).toBeInTheDocument()
      expect(minimizedTourButton?.closest('[aria-hidden="true"]')).not.toBeNull()
      expect(screen.getByText('1 of 6')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Skip tour' })).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Learn more' })).not.toBeInTheDocument()
      expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
        action: 'guide_shown',
        guide_id: 'integration.model_provider',
        task_id: 'integration',
      })

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      expect(screen.getByText('2 of 6')).toBeInTheDocument()
      expect(window.location.pathname).toBe('/integrations/tools/built-in')
      expect(mockRouterPush).not.toHaveBeenCalled()
      expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
        action: 'guide_completed',
        guide_id: 'integration.model_provider',
        task_id: 'integration',
      })

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('MCP') }),
      ).toBeInTheDocument()
      expect(screen.getByText('3 of 6')).toBeInTheDocument()
      expect(window.location.pathname).toBe('/integrations/tools/mcp')

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Data Source') }),
      ).toBeInTheDocument()
      expect(screen.getByText('4 of 6')).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Learn more' })).not.toBeInTheDocument()
      expect(window.location.pathname).toBe('/integrations/data-source')

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Trigger') }),
      ).toBeInTheDocument()
      expect(screen.getByText('5 of 6')).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Learn more' })).not.toBeInTheDocument()
      expect(window.location.pathname).toBe('/integrations/trigger')

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Update Settings') }),
      ).toBeInTheDocument()
      expect(screen.getByText('6 of 6')).toBeInTheDocument()
      expect(window.location.pathname).toBe('/integrations/tools/built-in')

      await user.click(screen.getByRole('button', { name: 'Got it' }))

      await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'integration' })
      expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
      expect(
        await screen.findByRole('region', { name: 'Step-by-step Tour completed' }),
      ).toBeInTheDocument()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Dismiss' })).toHaveFocus())
    } finally {
      targets.forEach((target) => target.remove())
    }
  })

  it('keeps the Integration update settings guide in the plan until its section target is rendered', async () => {
    setPathname('/integrations/model-provider')
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 0,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const targets = [
      STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationMcpNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationTriggerNav,
    ].map((targetName, index) => createTourTarget(targetName, 96 + index * 8))

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Model Provider') }),
      ).toBeInTheDocument()
      expect(screen.getByText('1 of 6')).toBeInTheDocument()

      // The Tool Plugin section renders the Update Settings target later than its nav item.
      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      expect(screen.getByText('2 of 6')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('MCP') }),
      ).toBeInTheDocument()
      expect(screen.getByText('3 of 6')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Data Source') }),
      ).toBeInTheDocument()
      expect(screen.getByText('4 of 6')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Trigger') }),
      ).toBeInTheDocument()
      expect(screen.getByText('5 of 6')).toBeInTheDocument()

      targets.push(createTourTarget(STEP_BY_STEP_TOUR_TARGETS.integrationUpdateSettings, 144))
      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Update Settings') }),
      ).toBeInTheDocument()
      expect(screen.getByText('6 of 6')).toBeInTheDocument()
    } finally {
      targets.forEach((target) => target.remove())
    }
  })

  it('skips the optional Integration update settings guide when plugin preferences permission is unavailable', async () => {
    setPathname('/integrations/model-provider')
    mockWorkspacePermissionKeys.value = [
      'app.create_and_management',
      'dataset.create_and_management',
      'dataset.external.connect',
      'plugin.model_config',
      'tool.manage',
      'mcp.manage',
      'api_extension.manage',
    ]
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 0,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const targets = [
      STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationMcpNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationDataSourceNav,
      STEP_BY_STEP_TOUR_TARGETS.integrationTriggerNav,
    ].map((targetName, index) => createTourTarget(targetName, 96 + index * 8))

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Model Provider') }),
      ).toBeInTheDocument()
      expect(screen.getByText('1 of 5')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      expect(screen.getByText('2 of 5')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('MCP') }),
      ).toBeInTheDocument()
      expect(screen.getByText('3 of 5')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Data Source') }),
      ).toBeInTheDocument()
      expect(screen.getByText('4 of 5')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Trigger') }),
      ).toBeInTheDocument()
      expect(screen.getByText('5 of 5')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))

      await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'integration' })
      expect(
        await screen.findByRole('region', { name: 'Step-by-step Tour completed' }),
      ).toBeInTheDocument()
      expect(
        screen.queryByRole('dialog', { name: guideDialogName('Update Settings') }),
      ).not.toBeInTheDocument()
    } finally {
      targets.forEach((target) => target.remove())
    }
  })

  it('skips the optional Learn Dify guide when the Studio empty section is not rendered', async () => {
    setPathname('/apps')
    setStepByStepTourTestState({
      activeTaskId: 'studio',
      activeGuideIndex: 2,
      activeGuideGroup: 'studioEmpty',
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home'],
      skipped: false,
    })
    const targets = [
      createTourTarget(STEP_BY_STEP_TOUR_TARGETS.studioEmptyTemplate, 120),
      createTourTarget(STEP_BY_STEP_TOUR_TARGETS.studioEmptyDSL, 300),
      createTourTarget(STEP_BY_STEP_TOUR_TARGETS.studioEmptyWorkflow, 390),
    ]

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Create a workflow') }),
      ).toBeInTheDocument()
      expect(screen.getByText('3 of 4')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))

      await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'studio' })
    } finally {
      targets.forEach((target) => target.remove())
    }
  })

  it('skips the optional app card action guide when no app card action target is rendered', async () => {
    setPathname('/apps')
    setStepByStepTourTestState({
      activeTaskId: 'studio',
      activeGuideIndex: 0,
      activeGuideGroup: 'studioWithApps',
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home'],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.studioWithAppsCreate, 72)
    const highlightPart = createTourHighlightPart(
      STEP_BY_STEP_TOUR_TARGETS.studioWithAppsCreateMenu,
      {
        height: 184,
        left: 1088,
        top: 120,
        width: 280,
      },
    )

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Create a new app') }),
      ).toBeInTheDocument()
      expect(screen.getByText('1 of 2')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Got it' }))
      await expectStepByStepTourPatch({ action: 'complete_task', task_id: 'studio' })
    } finally {
      highlightPart.remove()
      target.remove()
    }
  })

  it('skips the active walkthrough without completing the task', async () => {
    setPathname('/integrations/model-provider')
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 1,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav)

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Got it' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Skip tour' })).toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'Learn more' })).not.toBeInTheDocument()
      expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
        action: 'guide_shown',
        guide_id: 'integration.tool_plugin',
        task_id: 'integration',
      })

      await user.click(screen.getByRole('button', { name: 'Skip tour' }))

      expect(
        mockStepByStepTour.patchState.mock.calls.map(([variables]) => variables.body),
      ).not.toContainEqual(expect.objectContaining({ action: 'complete_task' }))
      expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
      await waitFor(() =>
        expect(screen.getByRole('button', { name: 'Minimize tour' })).toHaveFocus(),
      )
      expect(
        screen.queryByRole('dialog', { name: 'Step-by-step Tour recovery tip' }),
      ).not.toBeInTheDocument()
      expect(mockTrackEvent).toHaveBeenCalledWith('step_tour', {
        action: 'guide_skipped',
        guide_id: 'integration.tool_plugin',
        task_id: 'integration',
      })
    } finally {
      target.remove()
    }
  })

  it('focuses the primary action and skips the active walkthrough with Escape', async () => {
    setPathname('/integrations/model-provider')
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 1,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav)

    try {
      renderStepByStepTourMount()

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Got it' })).toHaveFocus())

      await user.keyboard('{Escape}')

      expect(
        screen.queryByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).not.toBeInTheDocument()
      expect(screen.getByRole('dialog', { name: 'Get to know Dify' })).toBeInTheDocument()
      expect(
        mockTrackEvent.mock.calls.filter(([, event]) => event.action === 'guide_skipped'),
      ).toEqual([
        [
          'step_tour',
          { action: 'guide_skipped', guide_id: 'integration.tool_plugin', task_id: 'integration' },
        ],
      ])
      expect(
        mockStepByStepTour.patchState.mock.calls.map(([variables]) => variables.body),
      ).not.toContainEqual(expect.objectContaining({ action: 'complete_task' }))
    } finally {
      target.remove()
    }
  })

  it('moves Tab from the coachmark into the target of a step that waits for the user', async () => {
    setStepByStepTourTestState({
      activeTaskId: 'home',
      activeGuideIndex: 0,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: [],
      skipped: false,
    })
    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.home, 120, {
      height: 180,
      left: 40,
      width: 360,
    })
    const lesson = document.createElement('button')
    lesson.textContent = 'Lesson'
    target.appendChild(lesson)

    try {
      renderStepByStepTourMount()

      const coachmark = await screen.findByRole('dialog', {
        name: guideDialogName('Pick a lesson to see how it works.'),
      })
      await waitFor(() => expect(coachmark).toHaveFocus())

      await user.tab()
      expect(screen.getByRole('button', { name: 'Skip tour' })).toHaveFocus()

      await user.tab()
      expect(lesson).toHaveFocus()
      expect(coachmark).toBeInTheDocument()
      expect(mockTrackEvent).not.toHaveBeenCalledWith(
        'step_tour',
        expect.objectContaining({ action: 'guide_skipped' }),
      )
    } finally {
      target.remove()
    }
  })

  it('waits for a late target behind a dialog and opens the coachmark after dismissal', async () => {
    setPathname('/integrations/model-provider')
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      activeGuideIndex: 1,
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })
    const { container } = renderStepByStepTourMount()
    render(
      <Dialog>
        <DialogTrigger>Open editor</DialogTrigger>
        <DialogContent>
          <DialogTitle>Editor</DialogTitle>
          <input aria-label="Editor field" />
        </DialogContent>
      </Dialog>,
    )

    expect(await screen.findByRole('button', { name: /^Get to know Dify/ })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Open editor' }))
    const field = await screen.findByRole('textbox', { name: 'Editor field' })
    await waitFor(() => expect(field).toHaveFocus())

    const target = createTourTarget(STEP_BY_STEP_TOUR_TARGETS.integrationToolPluginNav)
    container.append(target)
    const checkTargetAccess = vi.spyOn(container, 'closest')
    try {
      await waitFor(() => expect(checkTargetAccess).toHaveBeenCalled())
      expect(
        screen.queryByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).not.toBeInTheDocument()
      expect(field).toHaveFocus()
      await user.keyboard('{Escape}')

      expect(
        await screen.findByRole('dialog', { name: guideDialogName('Tool Plugin') }),
      ).toBeInTheDocument()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Got it' })).toHaveFocus())

      target.remove()

      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: guideDialogName('Tool Plugin') }),
        ).not.toBeInTheDocument(),
      )
    } finally {
      target?.remove()
    }
  })

  it('keeps the minimized tour control visible when an active guide target is unavailable', async () => {
    setPathname('/app/test-app/overview')
    setStepByStepTourTestState({
      activeTaskId: 'integration',
      manuallyEnabledWorkspaceIds: [TEST_WORKSPACE_ID],
      manuallyDisabledWorkspaceIds: [],
      minimized: true,
      completedTaskIds: ['home', 'studio', 'knowledge'],
      skipped: false,
    })

    renderStepByStepTourMount()

    expect(await screen.findAllByRole('button', { name: /^Get to know Dify/ })).not.toHaveLength(0)
  })
})
