import { act, fireEvent, render, screen } from '@testing-library/react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { createTestNavigation } from '../navigation'

function Probe() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [searchParams] = useSearchParams()
  const { token } = useParams<{ token: string }>()
  return (
    <div>
      <output>{`${pathname}?${searchParams} token=${token}`}</output>
      <Link to="/chat/abc?tab=link">Same page</Link>
      <button
        type="button"
        onClick={() => void navigate('/apps', { replace: true, preventScrollReset: true })}
      >
        Leave
      </button>
    </div>
  )
}

describe('createTestNavigation', () => {
  it('follows navigation within the page and only records navigation away from it', () => {
    const navigation = createTestNavigation({ url: '/chat/abc?tab=one', params: { token: 'abc' } })
    render(<Probe />, { wrapper: navigation.NavigationProvider })
    expect(screen.getByRole('status')).toHaveTextContent('/chat/abc?tab=one token=abc')

    fireEvent.click(screen.getByRole('link', { name: 'Same page' }))
    expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith('/chat/abc?tab=link')
    expect(screen.getByRole('status')).toHaveTextContent('/chat/abc?tab=link token=abc')

    fireEvent.click(screen.getByRole('button', { name: 'Leave' }))
    expect(navigation.router.replace).toHaveBeenCalledExactlyOnceWith('/apps', {
      preventScrollReset: true,
    })
    expect(navigation.url()).toBe('/chat/abc?tab=link')

    act(() => navigation.navigate('/chat/xyz', { params: { token: 'xyz' } }))
    expect(screen.getByRole('status')).toHaveTextContent('/chat/xyz? token=xyz')
  })

  it('rejects params that the URL does not carry', () => {
    expect(() => createTestNavigation({ url: '/chat', params: { token: 'abc' } })).toThrow(
      'Route param token=abc is missing from /chat',
    )
  })
})
