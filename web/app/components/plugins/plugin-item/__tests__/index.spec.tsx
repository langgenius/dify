import type { ComponentProps, ReactElement } from 'react'
import type { PluginDeclaration, PluginDetail } from '../../types'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { PluginCategoryEnum, PluginSource } from '../../types'
import Item from '../index'

const mockEnableMarketplace = vi.fn(() => true)

const mockTheme = vi.fn(() => 'light')
vi.mock('@/features/theme/hooks', () => ({
  useResolvedTheme: () => mockTheme(),
}))

const mockLangGeniusVersionInfo = vi.fn(() => ({
  current_env: '',
  current_version: '1.0.0',
  latest_version: '',
  release_notes: '',
  version: '',
}))

const createLangGeniusVersionInfo = (currentVersion: string) => ({
  current_env: '',
  current_version: currentVersion,
  latest_version: '',
  release_notes: '',
  version: '',
})

const noop = () => {}
const PluginItem = (props: Partial<ComponentProps<typeof Item>> & { plugin: PluginDetail }) => (
  <Item isSelected={false} onDelete={noop} onSelect={noop} {...props} />
)

const render = createNuqsTestRenderer((ui: ReactElement, permissionKeys: string[] = []) =>
  renderWithConsoleQuery(ui, {
    features: { plugin_github_install_enabled: true },
    accountProfileMeta: {
      currentVersion: mockLangGeniusVersionInfo().current_version,
    },
    systemFeatures: { enable_marketplace: mockEnableMarketplace() },
    workspacePermissionKeys: permissionKeys,
  }),
)

const createPluginDeclaration = (
  overrides: Partial<PluginDeclaration> = {},
): PluginDeclaration => ({
  plugin_unique_identifier: 'test-plugin-id',
  version: '1.0.0',
  author: 'test-author',
  icon: 'test-icon.png',
  icon_dark: 'test-icon-dark.png',
  name: 'test-plugin',
  category: PluginCategoryEnum.tool,
  label: { en_US: 'Test Plugin' } as unknown as PluginDeclaration['label'],
  description: { en_US: 'Test plugin description' } as unknown as PluginDeclaration['description'],
  created_at: '2024-01-01',
  resource: null,
  plugins: null,
  verified: false,
  endpoint: undefined as PluginDeclaration['endpoint'],
  model: null,
  tags: [],
  agent_strategy: null,
  meta: {
    version: '1.0.0',
    minimum_dify_version: '0.5.0',
  },
  trigger: {} as unknown as PluginDeclaration['trigger'],
  ...overrides,
})

const createPluginDetail = (overrides: Partial<PluginDetail> = {}): PluginDetail => ({
  id: 'plugin-1',
  created_at: '2024-01-01',
  updated_at: '2024-01-01',
  name: 'test-plugin',
  plugin_id: 'plugin-1',
  plugin_unique_identifier: 'test-author/test-plugin@1.0.0',
  declaration: createPluginDeclaration(),
  installation_id: 'install-1',
  tenant_id: 'tenant-1',
  endpoints_setups: 0,
  endpoints_active: 0,
  version: '1.0.0',
  latest_version: '1.0.0',
  latest_unique_identifier: 'test-author/test-plugin@1.0.0',
  source: PluginSource.marketplace,
  meta: {
    repo: 'test-author/test-plugin',
    version: '1.0.0',
    package: 'test-plugin.difypkg',
  },
  status: 'active',
  deprecated_reason: '',
  alternative_plugin_id: '',
  ...overrides,
})

beforeEach(() => {
  vi.clearAllMocks()
  mockTheme.mockReturnValue('light')
  mockEnableMarketplace.mockReturnValue(true)
  mockLangGeniusVersionInfo.mockReturnValue(createLangGeniusVersionInfo('1.0.0'))
})

describe('Installed plugin card', () => {
  const renderPluginForSource = (source: PluginSource, label: string, version: string) => {
    render(
      <PluginItem
        plugin={createPluginDetail({
          source,
          version: '2.0.0',
          meta: { repo: 'owner/repo', version: '1.5.0', package: 'pkg.difypkg' },
        })}
      />,
    )
    expect(screen.getByRole('button', { name: 'Test Plugin' })).toBeInTheDocument()
    expect(screen.getByText('Test plugin description')).toBeInTheDocument()
    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByText(version)).toBeInTheDocument()
  }

  it.each([
    {
      source: PluginSource.github,
      label: 'GitHub',
      version: '1.5.0',
      href: 'https://github.com/owner/repo',
    },
    {
      source: PluginSource.marketplace,
      label: 'marketplace',
      version: '2.0.0',
      href: expect.stringContaining('/plugins/test-author/test-plugin'),
    },
  ])(
    'shows the source, author, link, and installed version for $source plugins',
    ({ source, label, version, href }) => {
      renderPluginForSource(source, label, version)
      expect(screen.getByText('test-author')).toBeInTheDocument()
      expect(screen.getByRole('link', { name: new RegExp(label) })).toHaveAttribute('href', href)
    },
  )

  it.each([
    { source: PluginSource.local, label: 'Local Plugin' },
    { source: PluginSource.debugging, label: 'Debugging Plugin' },
  ])(
    'shows the source and installed version without author or link for $source plugins',
    ({ source, label }) => {
      renderPluginForSource(source, label, '2.0.0')
      expect(screen.queryByText('test-author')).not.toBeInTheDocument()
      expect(screen.queryByRole('link')).not.toBeInTheDocument()
    },
  )

  it('counts visible endpoint declarations independently of active endpoint instances', () => {
    render(
      <PluginItem
        plugin={createPluginDetail({
          declaration: createPluginDeclaration({
            endpoint: {
              settings: [],
              endpoints: [
                { path: '/first', method: 'POST' },
                { path: '/second', method: 'GET' },
                { path: '/hidden', method: 'GET', hidden: true },
              ],
            },
          }),
          endpoints_active: 0,
        })}
      />,
    )
    expect(screen.getByText('plugin.endpointsEnabled:{"num":2}')).toBeInTheDocument()
  })

  it.each(['0.3.0', '0.5.0', '1.0.0'])(
    'warns when Dify %s cannot run the installed plugin',
    (version) => {
      mockLangGeniusVersionInfo.mockReturnValue(createLangGeniusVersionInfo(version))
      render(<PluginItem plugin={createPluginDetail()} />)
      expect(!!screen.queryByRole('button', { name: /plugin.difyVersionNotCompatible/ })).toBe(
        version === '0.3.0',
      )
    },
  )

  it.each([
    { source: PluginSource.marketplace, enabled: true, expected: true },
    { source: PluginSource.marketplace, enabled: false, expected: false },
    { source: PluginSource.github, enabled: true, expected: false },
  ])(
    'reports withdrawal only for available marketplace entries: %j',
    ({ source, enabled, expected }) => {
      mockEnableMarketplace.mockReturnValue(enabled)
      const plugin = createPluginDetail({ source })
      const { rerender } = render(<PluginItem plugin={plugin} />)
      expect(screen.queryByText('plugin.deprecated')).not.toBeInTheDocument()
      rerender(
        <PluginItem
          plugin={{ ...plugin, status: 'deleted', deprecated_reason: 'No longer maintained' }}
        />,
      )
      expect(!!screen.queryByText('plugin.deprecated')).toBe(expected)
      expect(!!screen.queryByRole('link', { name: /marketplace/ })).toBe(
        source === PluginSource.marketplace && enabled,
      )
    },
  )

  it('selects the plugin from the card and keeps its actions separate', async () => {
    const user = userEvent.setup()
    const onDelete = vi.fn()
    const onSelect = vi.fn()
    render(<PluginItem plugin={createPluginDetail()} onDelete={onDelete} onSelect={onSelect} />, [
      'plugin.delete',
    ])
    const card = screen.getByRole('button', { name: 'Test Plugin' })
    await user.tab()
    expect(card).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledOnce()
    const action = screen.getByRole('button', { name: 'plugin.action.delete' })
    expect(card).not.toContainElement(action)
    expect(card).not.toContainElement(screen.getByRole('link', { name: /marketplace/ }))
    await user.click(action)
    expect(onDelete).toHaveBeenCalledOnce()
    expect(onSelect).toHaveBeenCalledOnce()
  })

  it.each([
    { source: PluginSource.github, canDelete: true, canUpdate: true, update: true, info: true },
    { source: PluginSource.github, canDelete: false, canUpdate: false, update: false, info: true },
    {
      source: PluginSource.marketplace,
      canDelete: false,
      canUpdate: true,
      update: false,
      info: false,
    },
  ])(
    'exposes permitted actions for $source (delete: $canDelete, update: $canUpdate)',
    ({ source, canDelete, canUpdate, update, info }) => {
      render(<PluginItem plugin={createPluginDetail({ source })} />, [
        ...(canDelete ? ['plugin.delete'] : []),
        ...(canUpdate ? ['plugin.install'] : []),
      ])
      expect(!!screen.queryByRole('button', { name: 'plugin.action.delete' })).toBe(canDelete)
      expect(!!screen.queryByRole('button', { name: 'plugin.action.checkForUpdates' })).toBe(update)
      expect(!!screen.queryByRole('button', { name: 'plugin.action.pluginInfo' })).toBe(info)
    },
  )

  it.each([
    { theme: 'dark', icon: 'light.png', dark: 'dark.png', expected: 'dark.png' },
    { theme: 'light', icon: 'light.png', dark: 'dark.png', expected: 'light.png' },
    { theme: 'dark', icon: 'light.png', dark: undefined, expected: 'light.png' },
    {
      theme: 'light',
      icon: 'https://example.com/icon.png',
      dark: undefined,
      expected: 'https://example.com/icon.png',
    },
  ])('resolves the plugin icon in $theme mode: $expected', ({ theme, icon, dark, expected }) => {
    mockTheme.mockReturnValue(theme)
    render(
      <PluginItem
        plugin={createPluginDetail({
          declaration: createPluginDeclaration({ icon, icon_dark: dark }),
        })}
      />,
    )
    expect(screen.getByAltText('')).toHaveAttribute('src', expect.stringContaining(expected))
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
  })
})
