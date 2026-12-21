import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { standaloneMarketplaceClient } from '@/app/components/plugins/marketplace/standalone/client'
import Link from '../link'
import { useRouter } from '../navigation'

function RouterProbe() {
  const router = useRouter()
  return (
    <div>
      <button type="button" onClick={() => router.replace('/plugins?q=agent', { scroll: false })}>
        Replace
      </button>
      <button type="button" onClick={() => router.push('/plugins/detail')}>
        Push
      </button>
      <Link href="/plugins/card">Card Link</Link>
      <Link href="/plugins/replaced" replace>
        Replace Link
      </Link>
    </div>
  )
}

describe('standalone navigation outside React Router', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
  })

  it('delegates useRouter and Link navigation to StandaloneRouterProvider when supplied', async () => {
    const user = userEvent.setup()
    const push = vi.fn()
    const replace = vi.fn()
    const { StandaloneRouterProvider } = standaloneMarketplaceClient

    render(
      <StandaloneRouterProvider router={{ push, replace }}>
        <RouterProbe />
      </StandaloneRouterProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'Replace' }))
    expect(replace).toHaveBeenCalledWith('/plugins?q=agent', { scroll: false })

    await user.click(screen.getByRole('button', { name: 'Push' }))
    expect(push).toHaveBeenCalledWith('/plugins/detail', undefined)

    await user.click(screen.getByRole('link', { name: 'Card Link' }))
    expect(push).toHaveBeenCalledWith('/plugins/card', { scroll: undefined })

    await user.click(screen.getByRole('link', { name: 'Replace Link' }))
    expect(replace).toHaveBeenCalledWith('/plugins/replaced', { scroll: undefined })
  })

  it('falls back to document location navigation in standalone production hosts without a router', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const user = userEvent.setup()
    const assignSpy = vi.spyOn(window.location, 'assign').mockImplementation(() => {})
    const replaceSpy = vi.spyOn(window.location, 'replace').mockImplementation(() => {})

    render(<RouterProbe />)

    await user.click(screen.getByRole('button', { name: 'Replace' }))
    expect(replaceSpy).toHaveBeenCalledWith('/plugins?q=agent')

    await user.click(screen.getByRole('button', { name: 'Push' }))
    expect(assignSpy).toHaveBeenCalledWith('/plugins/detail')

    await user.click(screen.getByRole('link', { name: 'Replace Link' }))
    expect(replaceSpy).toHaveBeenCalledWith('/plugins/replaced')
  })
})
