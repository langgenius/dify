import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactElement } from 'react'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { mockEmojiData } from '@/test/emoji-picker'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { SwitchAppDialogContent } from '../index'
import { useSwitchAppMutation } from '../use-switch-app-mutation'

const testNavigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

// Use real store - global zustand mock will auto-reset between tests

const mockConvertToWorkflow = vi.hoisted(() => vi.fn())
const mockDeleteOriginalApp = vi.hoisted(() => vi.fn())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.convertToWorkflow.post': (input) => mockConvertToWorkflow(input),
      'apps.byAppId.delete': (input) => mockDeleteOriginalApp(input),
    }),
  }
})

let deploymentEdition: 'CLOUD' | 'COMMUNITY' = 'COMMUNITY'
let mockPlan = {
  type: 'sandbox',
  usage: {
    buildApps: 0,
    teamMembers: 0,
    annotatedResponse: 0,
    documentsUploadQuota: 0,
    apiRateLimit: 0,
    triggerEvents: 0,
    vectorSpace: 0,
  },
  total: {
    buildApps: 10,
    teamMembers: 0,
    annotatedResponse: 0,
    documentsUploadQuota: 0,
    apiRateLimit: 0,
    triggerEvents: 0,
    vectorSpace: 0,
  },
}

vi.mock('@/app/components/billing/apps-full-in-dialog', () => ({
  default: ({ loc }: { loc: string }) => (
    <div data-testid="apps-full">
      AppsFull
      {loc}
    </div>
  ),
}))

const createMockApp = (overrides: Partial<AppPartial> = {}): AppPartial => ({
  id: 'app-123',
  name: 'Demo App',
  description: 'Demo description',
  author_name: 'Demo author',
  icon_type: 'emoji',
  icon: '🚀',
  icon_background: '#FFEAD5',
  icon_url: null,
  use_icon_as_answer_icon: false,
  mode: 'completion' as const,
  status: 'normal',
  created_at: Date.now(),
  updated_at: Date.now(),
  tags: [],
  access_mode: 'public',
  ...overrides,
})

const toastMocks = vi.hoisted(() => ({
  notify: vi.fn(),
  dismiss: vi.fn(),
  update: vi.fn(),
  promise: vi.fn(),
}))

vi.mock('@/app/notifications', () => ({
  toast: {
    success: (message: string, options?: Record<string, unknown>) =>
      toastMocks.notify({ type: 'success', message, ...options }),
    error: (message: string, options?: Record<string, unknown>) =>
      toastMocks.notify({ type: 'error', message, ...options }),
    warning: (message: string, options?: Record<string, unknown>) =>
      toastMocks.notify({ type: 'warning', message, ...options }),
    info: (message: string, options?: Record<string, unknown>) =>
      toastMocks.notify({ type: 'info', message, ...options }),
    dismiss: toastMocks.dismiss,
    update: toastMocks.update,
    promise: toastMocks.promise,
  },
}))

type SwitchAppDialogProps = {
  open: boolean
  sourceApp: AppPartial
  onClose: () => void
}

function SwitchAppDialog({ open, sourceApp, onClose }: SwitchAppDialogProps) {
  const switching = useSwitchAppMutation()

  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && switching.isPending) details.cancel()
        else if (!nextOpen) onClose()
      }}
    >
      <SwitchAppDialogContent
        sourceApp={sourceApp}
        isPending={switching.isPending}
        onSubmit={(body, removeOriginal) =>
          switching.mutate({ sourceApp, body, removeOriginal }, { onSuccess: onClose })
        }
      />
    </Dialog>
  )
}

const renderComponent = (overrides: Partial<SwitchAppDialogProps> = {}) => {
  const onClose = vi.fn()
  const appDetail = createMockApp()

  const utils = render(
    <SwitchAppDialog open sourceApp={appDetail} onClose={onClose} {...overrides} />,
  )

  return {
    ...utils,
    notify: toastMocks.notify,
    onClose,
    appDetail,
  }
}

function render(ui: ReactElement) {
  return renderWithConsoleQuery(ui, {
    systemFeatures: { deployment_edition: deploymentEdition },
    features: { apps: { size: mockPlan.usage.buildApps, limit: mockPlan.total.buildApps } },
  })
}

describe('SwitchAppDialogContent', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockConvertToWorkflow.mockReset()
    mockDeleteOriginalApp.mockReset()
    deploymentEdition = 'COMMUNITY'
    mockPlan = {
      type: 'sandbox',
      usage: {
        buildApps: 0,
        teamMembers: 0,
        annotatedResponse: 0,
        documentsUploadQuota: 0,
        apiRateLimit: 0,
        triggerEvents: 0,
        vectorSpace: 0,
      },
      total: {
        buildApps: 10,
        teamMembers: 0,
        annotatedResponse: 0,
        documentsUploadQuota: 0,
        apiRateLimit: 0,
        triggerEvents: 0,
        vectorSpace: 0,
      },
    }
  })

  // Rendering behavior for modal visibility and default values.
  describe('Rendering', () => {
    it('should not render modal content when show is false', () => {
      renderComponent({ open: false })

      expect(screen.queryByText('app.switch')).not.toBeInTheDocument()
    })
  })

  // Prop-driven UI states such as disabling actions.
  describe('Props', () => {
    it('should validate blank names and submit the current field value with Enter', async () => {
      const user = userEvent.setup()
      renderComponent()
      const nameInput = screen.getByRole('textbox', { name: 'app.newApp.name' })
      expect(screen.getByRole('group', { name: 'app.switchLabel' })).toContainElement(nameInput)
      await user.clear(nameInput)
      await user.type(nameInput, '   {Enter}')
      expect(await screen.findByText('explore.appCustomize.nameRequired')).toBeVisible()
      expect(mockConvertToWorkflow).not.toHaveBeenCalled()
      mockConvertToWorkflow.mockResolvedValue({ new_app_id: 'converted-app' })
      await user.clear(nameInput)
      await user.type(nameInput, 'Renamed workflow{Enter}')
      await waitFor(() =>
        expect(mockConvertToWorkflow).toHaveBeenCalledWith(
          expect.objectContaining({ body: expect.objectContaining({ name: 'Renamed workflow' }) }),
        ),
      )
    })

    it('should render the apps full warning when plan limits are reached', () => {
      deploymentEdition = 'CLOUD'
      mockPlan = {
        ...mockPlan,
        usage: { ...mockPlan.usage, buildApps: 10 },
        total: { ...mockPlan.total, buildApps: 10 },
      }
      renderComponent()

      expect(screen.getByTestId('apps-full')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'app.switchStart' })).toBeDisabled()
    })
  })

  // User interactions that trigger navigation and API calls.
  describe('Interactions', () => {
    it('should call onClose when cancel is clicked', async () => {
      const user = userEvent.setup()

      const { onClose } = renderComponent()

      await user.click(screen.getByRole('button', { name: 'app.newApp.Cancel' }))

      expect(onClose).toHaveBeenCalledTimes(1)
    })

    it('should call onClose when close button is clicked', async () => {
      const user = userEvent.setup()
      const { onClose } = renderComponent()

      await user.click(screen.getByRole('button', { name: /operation\.close$/ }))

      expect(onClose).toHaveBeenCalledTimes(1)
    })

    it('should switch app and navigate with push when keeping original', async () => {
      const user = userEvent.setup()

      const { appDetail, onClose } = renderComponent()
      mockConvertToWorkflow.mockResolvedValueOnce({
        new_app_id: 'new-app-001',
        permission_keys: ['app.acl.view_layout'],
      })

      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))

      await waitFor(() => {
        expect(mockConvertToWorkflow).toHaveBeenCalledWith({
          params: { app_id: appDetail.id },
          body: {
            name: 'Demo App(copy)',
            icon_type: 'emoji',
            icon: '🚀',
            icon_background: '#FFEAD5',
          },
        })
        expect(onClose).toHaveBeenCalledTimes(1)
        expect(testNavigation.router.push).toHaveBeenCalledWith('/app/new-app-001/workflow')
        expect(testNavigation.router.replace).not.toHaveBeenCalled()
      })
    })

    it('should update the icon through the picker before switching apps', async () => {
      const user = userEvent.setup()
      const { appDetail } = renderComponent()
      mockConvertToWorkflow.mockResolvedValueOnce({
        new_app_id: 'new-app-003',
        permission_keys: ['app.acl.view_layout'],
      })

      await user.click(screen.getByRole('button', { name: 'app.iconPicker.title' }))
      await waitFor(() => {
        expect(screen.getByPlaceholderText('app.iconPicker.search')).toBeInTheDocument()
      })

      await user.click(screen.getByRole('radio', { name: 'app.iconPicker.color.green' }))
      await user.click(screen.getByRole('button', { name: /iconPicker\.ok/ }))
      await waitFor(() => {
        expect(screen.queryByPlaceholderText('app.iconPicker.search')).not.toBeInTheDocument()
      })
      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))

      await waitFor(() => {
        expect(mockConvertToWorkflow).toHaveBeenCalledWith(
          expect.objectContaining({
            params: { app_id: appDetail.id },
            body: expect.objectContaining({
              icon_type: 'emoji',
              icon: '🚀',
              icon_background: '#F3FEE7',
            }),
          }),
        )
      })
    })

    it('should close the icon picker and reset remove-original confirmation when cancelled', async () => {
      const user = userEvent.setup()
      renderComponent()

      await user.click(screen.getByRole('button', { name: 'app.iconPicker.title' }))
      await waitFor(() => {
        expect(screen.getByPlaceholderText('app.iconPicker.search')).toBeInTheDocument()
      })
      await user.keyboard('{Escape}')
      await waitFor(() => {
        expect(screen.queryByPlaceholderText('app.iconPicker.search')).not.toBeInTheDocument()
      })
      expect(screen.queryByPlaceholderText('app.iconPicker.search')).not.toBeInTheDocument()

      await user.click(screen.getByText('app.removeOriginal'))
      expect(screen.getByRole('button', { name: 'common.operation.cancel' })).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

      expect(
        screen.queryByRole('button', { name: 'common.operation.confirm' }),
      ).not.toBeInTheDocument()
      expect(screen.getByRole('checkbox')).not.toBeChecked()
    })

    it('should delete the original app and use replace when remove original is confirmed', async () => {
      const user = userEvent.setup()

      const { appDetail } = renderComponent()
      mockConvertToWorkflow.mockResolvedValueOnce({
        new_app_id: 'new-app-002',
        permission_keys: ['app.acl.view_layout'],
      })

      await user.click(screen.getByText('app.removeOriginal'))
      const confirmButton = await screen.findByRole('button', { name: 'common.operation.confirm' })
      expect(mockDeleteOriginalApp).not.toHaveBeenCalled()
      await user.click(confirmButton)
      expect(mockDeleteOriginalApp).not.toHaveBeenCalled()
      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))

      await waitFor(() => {
        expect(mockDeleteOriginalApp).toHaveBeenCalledWith({
          params: { app_id: appDetail.id },
        })
      })
      expect(testNavigation.router.replace).toHaveBeenCalledWith('/app/new-app-002/workflow')
      expect(testNavigation.router.push).not.toHaveBeenCalled()
    })

    it('keeps conversion pending until original deletion settles and navigates to the created app if deletion fails', async () => {
      const user = userEvent.setup()
      const { onClose, notify } = renderComponent()
      mockConvertToWorkflow.mockResolvedValueOnce({
        new_app_id: 'converted-app',
        permission_keys: ['app.acl.view_layout'],
      })
      let rejectDeletion: (error: Error) => void = () => {}
      mockDeleteOriginalApp.mockImplementationOnce(
        () =>
          new Promise((_resolve, reject) => {
            rejectDeletion = reject
          }),
      )
      await user.click(screen.getByRole('checkbox'))
      await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))
      await waitFor(() => expect(mockDeleteOriginalApp).toHaveBeenCalledTimes(1))
      await user.keyboard('{Escape}')
      expect(onClose).not.toHaveBeenCalled()
      expect(screen.getByRole('button', { name: 'app.switchStart' })).toHaveAttribute(
        'aria-disabled',
        'true',
      )
      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))
      expect(mockConvertToWorkflow).toHaveBeenCalledTimes(1)
      await act(async () => rejectDeletion(new Error('Failed to delete original')))
      await waitFor(() =>
        expect(testNavigation.router.push).toHaveBeenCalledWith('/app/converted-app/workflow'),
      )
      expect(notify).toHaveBeenCalledWith({ type: 'error', message: 'Failed to delete original' })
      expect(mockConvertToWorkflow).toHaveBeenCalledTimes(1)
    })

    it('should notify error when switch app fails', async () => {
      const user = userEvent.setup()

      const { notify, onClose } = renderComponent()
      mockConvertToWorkflow.mockRejectedValueOnce(new Error('fail'))

      await user.click(screen.getByRole('button', { name: 'app.switchStart' }))

      await waitFor(() => {
        expect(notify).toHaveBeenCalledWith({
          type: 'error',
          message: 'fail',
        })
      })
      expect(onClose).not.toHaveBeenCalled()
    })
  })
})

mockEmojiData()
