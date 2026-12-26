import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Countdown from '../countdown'
import { COUNT_DOWN_KEY, COUNT_DOWN_TIME_MS } from '../storage'

describe('Countdown', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    localStorage.removeItem(COUNT_DOWN_KEY)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('continues from the stored time', () => {
    localStorage.setItem(COUNT_DOWN_KEY, '30000')
    render(<Countdown />)
    expect(screen.getByText('30s')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('enables resending when the stored countdown expires', () => {
    localStorage.setItem(COUNT_DOWN_KEY, '1000')
    render(<Countdown />)
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
    expect(Number(localStorage.getItem(COUNT_DOWN_KEY))).toBe(0)
  })

  it('resets the countdown and invokes the callback when resent', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    localStorage.setItem(COUNT_DOWN_KEY, '0')
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(localStorage.getItem(COUNT_DOWN_KEY)).toBe(String(COUNT_DOWN_TIME_MS))
    expect(onResend).toHaveBeenCalledOnce()
  })

  it('does not restart the countdown while resend is disabled', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    localStorage.setItem(COUNT_DOWN_KEY, '0')
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} resendDisabled />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(localStorage.getItem(COUNT_DOWN_KEY)).toBe('0')
    expect(onResend).not.toHaveBeenCalled()
  })

  it('lets the caller defer restarting the countdown until resend succeeds', async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    localStorage.setItem(COUNT_DOWN_KEY, '0')
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} restartOnResend={false} />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(localStorage.getItem(COUNT_DOWN_KEY)).toBe('0')
    expect(onResend).toHaveBeenCalledOnce()
  })
})
