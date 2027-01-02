import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Countdown from '../countdown'
import {
  COUNT_DOWN_TIME_MS,
  startVerificationCodeCountdown,
  verificationCodeResendAtStorage,
} from '../storage'

const STORAGE_KEY = 'verification-code-resend-at'
const BASE_TIME = 1_767_225_600_000
const originalSetItem = sessionStorage.setItem
const originalRemoveItem = sessionStorage.removeItem

const restoreSessionStorage = () => {
  Object.defineProperty(sessionStorage, 'setItem', {
    value: originalSetItem,
    configurable: true,
    writable: true,
  })
  Object.defineProperty(sessionStorage, 'removeItem', {
    value: originalRemoveItem,
    configurable: true,
    writable: true,
  })
}

describe('Countdown', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(BASE_TIME)
    verificationCodeResendAtStorage.reset()
  })

  afterEach(() => {
    restoreSessionStorage()
    vi.restoreAllMocks()
    verificationCodeResendAtStorage.reset()
    vi.useRealTimers()
  })

  it('shows the resend button immediately when nothing is stored', () => {
    render(<Countdown />)

    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
  })

  it('counts down from the stored timestamp without writing every tick and resets on end', () => {
    verificationCodeResendAtStorage.set(BASE_TIME + 30_000)
    const setItemSpy = vi.spyOn(sessionStorage, 'setItem')

    const { unmount } = render(<Countdown />)
    expect(screen.getByText('30s')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(5_000)
    })
    expect(screen.getByText('25s')).toBeInTheDocument()
    expect(setItemSpy).not.toHaveBeenCalled()

    unmount()
    act(() => {
      vi.advanceTimersByTime(20_000)
    })

    render(<Countdown />)
    expect(screen.getByText('5s')).toBeInTheDocument()
    expect(setItemSpy).not.toHaveBeenCalled()

    act(() => {
      vi.advanceTimersByTime(5_000)
    })
    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(verificationCodeResendAtStorage.get()).toBeNull()
  })

  it('shows the resend button immediately when the stored timestamp has already expired', () => {
    verificationCodeResendAtStorage.set(BASE_TIME - 1_000)

    render(<Countdown />)

    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
  })

  it('caps a far-future timestamp to COUNT_DOWN_TIME_MS and unlocks after waiting that duration', () => {
    verificationCodeResendAtStorage.set(BASE_TIME + 60 * 60 * 1000)

    render(<Countdown />)

    expect(screen.getByText(`${Math.round(COUNT_DOWN_TIME_MS / 1000)}s`)).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(COUNT_DOWN_TIME_MS)
    })

    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('ignores corrupt sessionStorage values and shows the resend button', () => {
    sessionStorage.setItem(STORAGE_KEY, '"not-a-timestamp"')

    render(<Countdown />)

    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
  })

  it('writes the resend timestamp once and invokes the callback when resent', async () => {
    const user = userEvent.setup()
    const setItemSpy = vi.spyOn(sessionStorage, 'setItem')
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(setItemSpy).toHaveBeenCalledTimes(1)
    expect(JSON.parse(sessionStorage.getItem(STORAGE_KEY)!)).toBe(BASE_TIME + COUNT_DOWN_TIME_MS)
    expect(screen.getByText(`${Math.round(COUNT_DOWN_TIME_MS / 1000)}s`)).toBeInTheDocument()
    expect(onResend).toHaveBeenCalledOnce()
  })

  it('does not restart the countdown while resend is disabled', async () => {
    const user = userEvent.setup()
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} resendDisabled />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(onResend).not.toHaveBeenCalled()
  })

  it('reacts to an external countdown start when restartOnResend is false without remounting', async () => {
    const user = userEvent.setup()
    const onResend = vi.fn()
    render(<Countdown onResend={onResend} restartOnResend={false} />)

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
    expect(onResend).toHaveBeenCalledOnce()

    act(() => {
      startVerificationCodeCountdown()
    })

    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getByText(`${Math.round(COUNT_DOWN_TIME_MS / 1000)}s`)).toBeInTheDocument()
  })

  it('still counts down and finishes when sessionStorage rejects writes', async () => {
    const user = userEvent.setup()
    vi.spyOn(sessionStorage, 'setItem').mockImplementation(() => {
      throw new Error('Storage blocked')
    })
    vi.spyOn(sessionStorage, 'removeItem').mockImplementation(() => {
      throw new Error('Storage blocked')
    })

    render(<Countdown />)
    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    expect(screen.getByText(`${Math.round(COUNT_DOWN_TIME_MS / 1000)}s`)).toBeInTheDocument()

    act(() => {
      vi.advanceTimersByTime(COUNT_DOWN_TIME_MS)
    })

    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
  })
})
