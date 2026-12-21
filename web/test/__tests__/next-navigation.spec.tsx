import { act, render, screen, waitFor } from '@testing-library/react'
import { useQueryState } from 'nuqs'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { useLocation, useNavigate } from 'react-router'
import { usePathname, useSearchParams } from '@/next/navigation'
import { createTestNavigation } from '../next-navigation'

describe('createTestNavigation bidirectional sync', () => {
  it('synchronizes router-originated updates (useNavigate and nuqs shallow: false) without ping-pong looping', async () => {
    let renderCount = 0

    function Probe() {
      renderCount += 1
      const rrNavigate = useNavigate()
      const rrLocation = useLocation()
      const pathname = usePathname()
      const searchParams = useSearchParams()
      const [tab, setTab] = useQueryState('tab', { shallow: false })

      return (
        <div>
          <span data-testid="rr-url">{`${rrLocation.pathname}${rrLocation.search}`}</span>
          <span data-testid="next-url">{`${pathname}?${searchParams.toString()}`}</span>
          <span data-testid="nuqs-tab">{tab ?? 'none'}</span>
          <button type="button" onClick={() => void rrNavigate('/apps?tab=router')}>
            RouterNav
          </button>
          <button type="button" onClick={() => void setTab('nuqs-deep')}>
            NuqsDeep
          </button>
        </div>
      )
    }

    window.history.replaceState(null, '', '/apps?tab=initial')
    const navigation = createTestNavigation({ url: '/apps?tab=initial' })
    render(
      <navigation.NavigationProvider>
        <NuqsAdapter>
          <Probe />
        </NuqsAdapter>
      </navigation.NavigationProvider>,
    )

    expect(screen.getByTestId('rr-url')).toHaveTextContent('/apps?tab=initial')
    expect(screen.getByTestId('nuqs-tab')).toHaveTextContent('initial')

    const beforeRouterNav = renderCount
    await act(async () => {
      screen.getByRole('button', { name: 'RouterNav' }).click()
    })

    expect(navigation.url()).toBe('/apps?tab=router')
    expect(screen.getByTestId('rr-url')).toHaveTextContent('/apps?tab=router')
    expect(screen.getByTestId('next-url')).toHaveTextContent('/apps?tab=router')
    expect(renderCount - beforeRouterNav).toBeLessThan(10)

    const beforeNuqsNav = renderCount
    await act(async () => {
      screen.getByRole('button', { name: 'NuqsDeep' }).click()
    })

    await waitFor(() => {
      expect(navigation.url()).toBe('/apps?tab=nuqs-deep')
    })
    expect(screen.getByTestId('rr-url')).toHaveTextContent('/apps?tab=nuqs-deep')
    expect(screen.getByTestId('next-url')).toHaveTextContent('/apps?tab=nuqs-deep')
    expect(screen.getByTestId('nuqs-tab')).toHaveTextContent('nuqs-deep')
    expect(renderCount - beforeNuqsNav).toBeLessThan(10)

    await act(async () => {
      navigation.navigate('/apps?tab=external')
    })

    expect(navigation.url()).toBe('/apps?tab=external')
    expect(screen.getByTestId('rr-url')).toHaveTextContent('/apps?tab=external')
    expect(screen.getByTestId('next-url')).toHaveTextContent('/apps?tab=external')
  })
})
