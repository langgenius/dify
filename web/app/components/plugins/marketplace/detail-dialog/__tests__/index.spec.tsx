import type { ReactElement } from 'react'
import type { consoleClient } from '@/service/console'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { ThemeProvider } from '@/features/theme/provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { stubIframeContentWindow } from '@/test/iframe'
import { MarketplaceInstallPermissionContext } from '../../install-permission'
import { PluginDetailDialogContent } from '../index'

const mocks = vi.hoisted(() => ({
  install: vi.fn<typeof consoleClient.workspaces.current.plugin.install.marketplace.post>(),
  installations:
    vi.fn<typeof consoleClient.workspaces.current.plugin.list.installations.ids.post>(),
}))

// Preserve query construction while keeping the external iframe document local.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/marketplace/links')>()
  const toBlank = (url: string) =>
    `about:blank${new URL(url, 'https://marketplace.example.test').search}`
  return {
    ...actual,
    marketplaceLinks: {
      ...actual.marketplaceLinks,
      plugin: (...args: Parameters<typeof actual.marketplaceLinks.plugin>) =>
        toBlank(actual.marketplaceLinks.plugin(...args)),
    },
  }
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': mocks.installations,
      'workspaces.current.plugin.install.marketplace.post': mocks.install,
    }),
  }
})

const render = (ui: ReactElement, canInstall = true) => {
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  const withPermission = (content: ReactElement) => (
    <MarketplaceInstallPermissionContext value={canInstall}>
      {content}
    </MarketplaceInstallPermissionContext>
  )
  const view = renderWithConsoleQuery(withPermission(ui), { queryClient })
  return { ...view, rerender: (content: ReactElement) => view.rerender(withPermission(content)) }
}

const plugin = createMarketplacePluginFixture()

describe('PluginDetailDialogContent', () => {
  beforeEach(() => {
    stubIframeContentWindow()
    mocks.install.mockReset().mockResolvedValue({ all_installed: true, task_id: '' })
    mocks.installations.mockReset().mockResolvedValue({ plugins: [] })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('renders the marketplace detail route in modal mode and closes in place', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()

    render(
      <ThemeProvider defaultPreference="dark">
        <Dialog open onOpenChange={onOpenChange}>
          <PluginDetailDialogContent isInstalled plugin={plugin} />
        </Dialog>
      </ThemeProvider>,
    )

    const frame = screen.getByTitle('Plugin A · plugin.detailPanel.operation.detail')
    const params = new URL(frame.getAttribute('src')!).searchParams
    expect(Object.fromEntries(params)).toMatchObject({
      installed: 'true',
      language: 'en-US',
      source: window.location.origin,
      theme: 'dark',
      view: 'modal',
      canInstall: 'true',
    })
    expect(frame).toHaveAttribute('allow', 'clipboard-write')

    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    expect(onOpenChange).toHaveBeenCalledWith(false, expect.anything())
  })

  const getInstalledFlag = (frame: HTMLElement) =>
    new URL(frame.getAttribute('src')!).searchParams.get('installed')

  it('looks the plugin up again on each open instead of trusting an earlier answer', async () => {
    const dialog = (open: boolean) => (
      <ThemeProvider defaultPreference="dark">
        <Dialog open={open}>
          <PluginDetailDialogContent plugin={plugin} />
        </Dialog>
      </ThemeProvider>
    )
    const { rerender } = render(dialog(true))
    expect(getInstalledFlag(await screen.findByTitle(/^Plugin A/))).toBe('false')

    rerender(dialog(false))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    mocks.installations.mockResolvedValue({
      plugins: [createPluginEntity({ plugin_id: plugin.plugin_id })],
    })
    rerender(dialog(true))

    expect(getInstalledFlag(await screen.findByTitle(/^Plugin A/))).toBe('true')
  })

  it('shows the plugin as not installed when the lookup fails', async () => {
    mocks.installations.mockRejectedValue(new Error('Lookup failed'))
    render(
      <ThemeProvider defaultPreference="dark">
        <Dialog open>
          <PluginDetailDialogContent plugin={plugin} />
        </Dialog>
      </ThemeProvider>,
    )

    expect(getInstalledFlag(await screen.findByTitle(/^Plugin A/))).toBe('false')
  })

  it('keeps the open document when the plugin becomes installed', () => {
    const dialog = (isInstalled: boolean) => (
      <ThemeProvider defaultPreference="dark">
        <Dialog open>
          <PluginDetailDialogContent isInstalled={isInstalled} plugin={plugin} />
        </Dialog>
      </ThemeProvider>
    )
    const { rerender } = render(dialog(false))
    const frame = screen.getByTitle(/^Plugin A/)

    rerender(dialog(true))

    expect(screen.getByTitle(/^Plugin A/)).toBe(frame)
    expect(getInstalledFlag(frame)).toBe('false')
  })

  it('installs from the embedded detail frame without opening a confirmation dialog', async () => {
    render(
      <ThemeProvider defaultPreference="dark">
        <Dialog open onOpenChange={vi.fn()}>
          <PluginDetailDialogContent isInstalled={false} plugin={plugin} />
        </Dialog>
      </ThemeProvider>,
    )

    const frame = screen.getByTitle<HTMLIFrameElement>(
      'Plugin A · plugin.detailPanel.operation.detail',
    )
    const postMessage = vi.spyOn(frame.contentWindow!, 'postMessage')
    const installRequest = {
      type: 'dify-marketplace:install-plugin',
      pluginUniqueIdentifier: plugin.latest_package_identifier,
    }
    fireEvent(
      window,
      new MessageEvent('message', {
        data: installRequest,
        origin: 'https://attacker.example',
        source: frame.contentWindow,
      }),
    )
    fireEvent(
      window,
      new MessageEvent('message', {
        data: {
          ...installRequest,
          pluginUniqueIdentifier: 'another/plugin:1.0.0',
        },
        origin: 'null',
        source: frame.contentWindow,
      }),
    )
    expect(mocks.install).not.toHaveBeenCalled()

    fireEvent(
      window,
      new MessageEvent('message', {
        data: installRequest,
        origin: 'null',
        source: frame.contentWindow,
      }),
    )

    await waitFor(() => expect(mocks.install).toHaveBeenCalledOnce())
    expect(mocks.install).toHaveBeenCalledWith({
      body: { plugin_unique_identifiers: [plugin.latest_package_identifier] },
    })
    expect(screen.queryByRole('dialog', { name: 'plugin.installModal.installPlugin' })).toBeNull()

    await waitFor(() => {
      expect(postMessage).toHaveBeenCalledWith(
        {
          type: 'dify-marketplace:install-plugin-status',
          pluginUniqueIdentifier: plugin.latest_package_identifier,
          status: 'success',
        },
        'null',
      )
    })
  })

  it('does not install when the workspace lacks plugin.install', async () => {
    render(
      <ThemeProvider defaultPreference="dark">
        <Dialog open onOpenChange={vi.fn()}>
          <PluginDetailDialogContent isInstalled={false} plugin={plugin} />
        </Dialog>
      </ThemeProvider>,
      false,
    )

    const frame = screen.getByTitle<HTMLIFrameElement>(
      'Plugin A · plugin.detailPanel.operation.detail',
    )
    expect(new URL(frame.getAttribute('src')!).searchParams.get('canInstall')).toBe('false')
    const postMessage = vi.spyOn(frame.contentWindow!, 'postMessage')
    fireEvent(
      window,
      new MessageEvent('message', {
        data: {
          type: 'dify-marketplace:install-plugin',
          pluginUniqueIdentifier: plugin.latest_package_identifier,
        },
        origin: 'null',
        source: frame.contentWindow,
      }),
    )

    expect(mocks.install).not.toHaveBeenCalled()
    await waitFor(() => {
      expect(postMessage).toHaveBeenCalledWith(
        {
          type: 'dify-marketplace:install-plugin-status',
          pluginUniqueIdentifier: plugin.latest_package_identifier,
          status: 'failed',
        },
        'null',
      )
    })
  })

  it('ignores a late install result after the timeout has already settled', async () => {
    vi.useFakeTimers()
    const installation = createDeferred<Awaited<ReturnType<typeof mocks.install>>>()
    mocks.install.mockReturnValue(installation.promise)

    try {
      render(
        <ThemeProvider defaultPreference="dark">
          <Dialog open onOpenChange={vi.fn()}>
            <PluginDetailDialogContent isInstalled={false} plugin={plugin} />
          </Dialog>
        </ThemeProvider>,
      )

      const frame = screen.getByTitle<HTMLIFrameElement>(
        'Plugin A · plugin.detailPanel.operation.detail',
      )
      const postMessage = vi.spyOn(frame.contentWindow!, 'postMessage')
      fireEvent(
        window,
        new MessageEvent('message', {
          data: {
            type: 'dify-marketplace:install-plugin',
            pluginUniqueIdentifier: plugin.latest_package_identifier,
          },
          origin: 'null',
          source: frame.contentWindow,
        }),
      )

      await act(async () => vi.advanceTimersByTimeAsync(5 * 60 * 1000))
      expect(postMessage).toHaveBeenCalledWith(
        {
          type: 'dify-marketplace:install-plugin-status',
          pluginUniqueIdentifier: plugin.latest_package_identifier,
          status: 'timeout',
        },
        'null',
      )

      await act(async () => {
        installation.resolve({ all_installed: true, task_id: '' })
        await installation.promise
        await vi.advanceTimersByTimeAsync(0)
      })

      expect(postMessage).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})
