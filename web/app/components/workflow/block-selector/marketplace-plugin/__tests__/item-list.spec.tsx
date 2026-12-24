import { renderHook, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useTranslation } from 'react-i18next'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { marketplaceLinks } from '@/features/marketplace/links'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createPlugin } from '../../__tests__/factories'
import useStickyScroll, { ScrollPosition } from '../../use-sticky-scroll'
import Item from '../item'
import List from '../list'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

vi.mock('@/app/components/plugins/install-plugin/install-from-marketplace', () => ({
  default: ({
    open = true,
    uniqueIdentifier,
    onClose,
    onSuccess,
  }: {
    open?: boolean
    uniqueIdentifier: string
    onClose: () => void
    onSuccess: () => void
  }) =>
    !open ? null : (
      <div data-testid="install-from-marketplace">
        {uniqueIdentifier}
        <button type="button" onClick={onSuccess}>
          install-success
        </button>
        <button type="button" onClick={onClose}>
          install-close
        </button>
      </div>
    ),
}))

vi.mock(
  '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission',
  () => ({
    default: () => ({
      canInstallPlugin: true,
      currentDifyVersion: '1.0.0',
    }),
  }),
)

vi.mock('../../use-sticky-scroll', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../use-sticky-scroll')>()),
  default: vi.fn(),
}))

describe('Marketplace plugin selector components', () => {
  let i18n: ReturnType<typeof useTranslation>['i18n']

  beforeEach(() => {
    vi.clearAllMocks()
    i18n = renderHook(() => useTranslation(['plugin'])).result.current.i18n
    i18n.language = 'en-US'
    vi.mocked(useStickyScroll).mockReturnValue({
      handleScroll: vi.fn(),
      scrollPosition: ScrollPosition.belowTheWrap,
    })
  })

  it.each([
    { locale: 'zh-Hans', language: 'zh_Hans', label: '搜索插件', brief: '搜索文档' },
    { locale: 'ja-JP', language: 'ja_JP', label: '検索プラグイン', brief: 'ドキュメントを検索' },
    {
      locale: 'pt-BR',
      language: 'pt_BR',
      label: 'Plugin de pesquisa',
      brief: 'Pesquisa documentos',
    },
  ])('should display marketplace metadata in $locale', ({ locale, language, label, brief }) => {
    i18n.language = locale

    render(
      <Item
        marketplace={marketplaceLinks}
        payload={createPlugin({
          label: { en_US: 'Search Plugin', zh_Hans: '搜索插件', [language]: label },
          brief: { en_US: 'Searches documents', zh_Hans: '搜索文档', [language]: brief },
        })}
      />,
    )

    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByText(brief)).toBeInTheDocument()
    expect(screen.queryByText('Search Plugin')).not.toBeInTheDocument()
    expect(screen.queryByText('Searches documents')).not.toBeInTheDocument()
  })

  it('should fall back to English when marketplace metadata has no current-language translation', () => {
    i18n.language = 'ja-JP'

    render(
      <Item
        marketplace={marketplaceLinks}
        payload={createPlugin({
          label: { en_US: 'Search Plugin', zh_Hans: '搜索插件' },
          brief: { en_US: 'Searches documents', zh_Hans: '搜索文档' },
        })}
      />,
    )

    expect(screen.getByText('Search Plugin')).toBeInTheDocument()
    expect(screen.getByText('Searches documents')).toBeInTheDocument()
  })

  it('should render marketplace plugin metadata and open install modal', async () => {
    const user = userEvent.setup()

    render(
      <Item
        marketplace={marketplaceLinks}
        payload={createPlugin({
          org: 'LangGenius',
          latest_package_identifier: 'plugin-1@2.0.0',
          install_count: 1200,
          label: { en_US: 'Search Plugin', zh_Hans: 'Search Plugin' },
          brief: { en_US: 'Searches documents', zh_Hans: 'Searches documents' },
        })}
      />,
    )

    expect(screen.getByText('Search Plugin')).toBeInTheDocument()
    expect(screen.getByText('Searches documents')).toBeInTheDocument()
    expect(screen.getByText('LangGenius')).toBeInTheDocument()

    const installButton = screen.getByRole('button', { name: 'plugin.installAction' })
    const actionButton = screen.getByRole('button', { name: 'common.operation.more' })

    await user.tab()
    expect(installButton).toHaveFocus()
    await user.tab()
    expect(actionButton).toHaveFocus()

    installButton.focus()
    await user.keyboard('{Enter}')

    expect(screen.getByTestId('install-from-marketplace')).toHaveTextContent('plugin-1@2.0.0')

    await user.click(screen.getByRole('button', { name: 'install-success' }))

    expect(screen.queryByTestId('install-from-marketplace')).not.toBeInTheDocument()
  })

  it('should expose separate keyboard actions for scrolling to and searching marketplace results', async () => {
    const user = userEvent.setup()
    const scrollIntoView = vi.fn()
    const originalScrollIntoView = HTMLElement.prototype.scrollIntoView
    HTMLElement.prototype.scrollIntoView = scrollIntoView

    try {
      render(
        <List
          marketplace={marketplaceLinks}
          wrapElemRef={{ current: document.createElement('div') }}
          list={[createPlugin()]}
          searchText="filtered"
          tags={[]}
          category={PluginCategoryEnum.tool}
        />,
      )

      const scrollButton = screen.getByRole('button', { name: 'plugin.fromMarketplace' })
      const searchLink = screen.getByRole('link', {
        name: 'plugin.searchInMarketplace common.operation.opensInNewTab',
      })

      scrollButton.focus()
      await user.keyboard('{Enter}')

      expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' })
      expect(searchLink).toHaveAttribute('href', expect.stringContaining('q=filtered'))
    } finally {
      HTMLElement.prototype.scrollIntoView = originalScrollIntoView
    }
  })

  it('should expose marketplace navigation as links when the results are already visible', () => {
    vi.mocked(useStickyScroll).mockReturnValue({
      handleScroll: vi.fn(),
      scrollPosition: ScrollPosition.showing,
    })

    render(
      <List
        marketplace={marketplaceLinks}
        wrapElemRef={{ current: document.createElement('div') }}
        list={[createPlugin()]}
        searchText="filtered"
        tags={['rag']}
        category={PluginCategoryEnum.tool}
      />,
    )

    const marketplaceLink = screen.getByRole('link', { name: 'plugin.fromMarketplace' })
    expect(marketplaceLink).toHaveAttribute('href', expect.stringContaining('q=filtered'))
    expect(marketplaceLink).toHaveAttribute('href', expect.stringContaining('tags=rag'))
    expect(screen.queryByRole('button', { name: 'plugin.fromMarketplace' })).not.toBeInTheDocument()
  })

  it('should render find-more footer for empty filters and marketplace results for filtered searches', () => {
    const wrapElemRef = { current: document.createElement('div') }
    const plugin = createPlugin({
      label: { en_US: 'Filtered Plugin', zh_Hans: 'Filtered Plugin' },
    })

    const { rerender } = render(
      <List
        marketplace={marketplaceLinks}
        wrapElemRef={wrapElemRef}
        list={[]}
        searchText=""
        tags={[]}
        category={PluginCategoryEnum.tool}
      />,
    )

    const findMoreLink = screen.getByRole('link', { name: /plugin\.findMoreInMarketplace/i })
    expect(new URL(findMoreLink.getAttribute('href')!, window.location.href).pathname).toBe(
      '/plugins/tool',
    )

    rerender(
      <List
        marketplace={marketplaceLinks}
        wrapElemRef={wrapElemRef}
        list={[plugin]}
        searchText="filtered"
        tags={['rag']}
        category={PluginCategoryEnum.tool}
      />,
    )

    expect(screen.getByText('plugin.fromMarketplace')).toBeInTheDocument()
    expect(screen.getByText('Filtered Plugin')).toBeInTheDocument()
    const marketplaceSearchLinks = screen.getAllByRole('link', {
      name: /plugin\.searchInMarketplace/i,
    })
    expect(marketplaceSearchLinks).toHaveLength(1)
    expect(marketplaceSearchLinks[0]).toHaveAttribute('href', expect.stringContaining('q=filtered'))
    expect(marketplaceSearchLinks[0]).toHaveAttribute(
      'href',
      expect.stringContaining('/plugins/tool'),
    )
  })

  it('should hide the marketplace footer when requested and no filters are active', () => {
    const { container } = render(
      <List
        marketplace={marketplaceLinks}
        wrapElemRef={{ current: document.createElement('div') }}
        list={[]}
        searchText=""
        tags={[]}
        hideFindMoreFooter
      />,
    )

    expect(container).toBeEmptyDOMElement()
  })
})
