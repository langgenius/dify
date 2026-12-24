import { fireEvent, screen } from '@testing-library/react'
import { DEFAULT_HOVER_INTENT_DELAY_MS } from '@/hooks/use-prefetch-on-intent'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import MainNavLink from '../nav-link'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

const fetchCurrentWorkspace = vi.hoisted(() => vi.fn(() => new Promise(() => {})))
const fetchSkills = vi.hoisted(() => vi.fn().mockResolvedValue({ data: [], has_more: false }))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.summary.get': fetchCurrentWorkspace,
      'workspaces.current.skills.get': fetchSkills,
    }),
  }
})

beforeEach(() => {
  fetchCurrentWorkspace.mockClear()
  fetchSkills.mockClear()
})

it('keeps non-Studio navigation independent of Console workspace data', () => {
  const destinations = [
    { href: '/my-apps', label: 'My Apps' },
    { href: '/connections', label: 'Connections' },
    { href: '/account', label: 'Account' },
  ]

  renderWithConsoleQuery(
    <>
      {destinations.map((destination) => (
        <MainNavLink
          key={destination.href}
          item={{
            ...destination,
            icon: 'i-ri-apps-line',
            activeIcon: 'i-ri-apps-fill',
            active: (pathname) =>
              pathname === destination.href || pathname.startsWith(`${destination.href}/`),
          }}
          pathname="/connections/drive"
        />
      ))}
    </>,
    { currentWorkspace: null },
  )

  for (const { href, label } of [
    { href: '/my-apps', label: 'My Apps' },
    { href: '/account', label: 'Account' },
  ]) {
    const link = screen.getByRole('link', { name: label })
    expect(link).toHaveAttribute('href', href)
    expect(link).not.toHaveAttribute('aria-current')
  }
  const activeLink = screen.getByRole('link', { name: 'Connections' })
  expect(activeLink).toHaveAttribute('href', '/connections')
  expect(activeLink).toHaveAttribute('aria-current', 'page')
  expect(fetchCurrentWorkspace).not.toHaveBeenCalled()
})

it('debounces hover intent prefetch and cancels when leaving early', () => {
  vi.useFakeTimers()
  try {
    renderWithConsoleQuery(
      <MainNavLink
        item={{
          href: '/skills',
          label: 'Skills',
          icon: 'i-ri-apps-line',
          activeIcon: 'i-ri-apps-fill',
          active: (pathname) => pathname === '/skills',
        }}
        pathname="/apps"
      />,
    )

    const link = screen.getByRole('link', { name: 'Skills' })

    // Quick sweep across the link should not trigger prefetch.
    fireEvent.pointerEnter(link)
    vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS - 10)
    fireEvent.pointerLeave(link)
    vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    expect(fetchSkills).not.toHaveBeenCalled()

    // Sustained hover triggers prefetch after the intent delay.
    fireEvent.pointerEnter(link)
    vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS)
    expect(fetchSkills).toHaveBeenCalledTimes(1)
  } finally {
    vi.useRealTimers()
  }
})

it('prefetches immediately on primary pointerDown and ignores modified clicks', () => {
  renderWithConsoleQuery(
    <MainNavLink
      item={{
        href: '/skills',
        label: 'Skills',
        icon: 'i-ri-apps-line',
        activeIcon: 'i-ri-apps-fill',
        active: (pathname) => pathname === '/skills',
      }}
      pathname="/apps"
    />,
  )

  const link = screen.getByRole('link', { name: 'Skills' })
  fireEvent.pointerDown(link, { button: 2 })
  fireEvent.pointerDown(link, { button: 0, metaKey: true })
  expect(fetchSkills).not.toHaveBeenCalled()

  fireEvent.pointerDown(link, { button: 0 })
  expect(fetchSkills).toHaveBeenCalledTimes(1)
})

it('requests nothing for the open page, whatever its filters', () => {
  renderWithConsoleQuery(
    <MainNavLink
      item={{
        href: '/skills?keyword=sales',
        label: 'Skills',
        icon: 'i-ri-apps-line',
        activeIcon: 'i-ri-apps-fill',
        active: (pathname) => pathname === '/skills',
      }}
      pathname="/skills"
    />,
  )

  fireEvent.pointerDown(screen.getByRole('link', { name: 'Skills' }), { button: 0 })

  expect(fetchSkills).not.toHaveBeenCalled()
})
