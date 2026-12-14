import { useState } from 'react'
import { render } from 'vitest-browser-react'
import SignInConfirmation from '..'

const app = {
  title: 'Research Assistant',
  description: 'Find and organize useful research.',
  icon: '🤖',
  icon_type: 'emoji' as const,
  icon_background: '#FFEAD5',
  icon_url: null,
}

async function setupPendingConfirmation(buttonName: string) {
  const onConfirm = vi.fn()
  const onSwitchAccount = vi.fn()
  function Confirmation() {
    const [pending, setPending] = useState<'add' | 'switch' | null>(null)
    return (
      <SignInConfirmation
        accountName="Reader"
        app={app}
        continueHref="/chat/current-app"
        isSubmitting={pending === 'add'}
        isSwitchingAccount={pending === 'switch'}
        onConfirm={(choice) => {
          onConfirm(choice)
          setPending('add')
        }}
        onSwitchAccount={() => {
          onSwitchAccount()
          setPending('switch')
        }}
      />
    )
  }
  const screen = await render(<Confirmation />)
  const add = screen.getByRole('radio', { name: 'login.history.add' })
  const remove = screen.getByRole('radio', { name: 'login.history.delete' })
  await add.click()
  await screen.getByRole('button', { name: buttonName }).click()

  await expect.element(add).toBeChecked()
  await expect.element(add).toBeDisabled()
  await expect.element(remove).toBeDisabled()
  await expect
    .element(screen.getByRole('button', { name: 'login.history.addAndContinue' }))
    .toBeDisabled()
  await expect
    .element(screen.getByRole('button', { name: 'login.history.useDifferentAccount' }))
    .toBeDisabled()
  await expect.element(screen.getByRole('button', { name: 'login.history.notNow' })).toBeDisabled()
  await expect
    .element(screen.getByRole('link', { name: 'login.history.notNow' }))
    .not.toBeInTheDocument()
  return { onConfirm, onSwitchAccount }
}

it('blocks conflicting actions while add is pending', async () => {
  const { onConfirm, onSwitchAccount } = await setupPendingConfirmation(
    'login.history.addAndContinue',
  )
  expect(onConfirm).toHaveBeenCalledExactlyOnceWith('add')
  expect(onSwitchAccount).not.toHaveBeenCalled()
})

it('blocks conflicting actions while switch is pending', async () => {
  const { onConfirm, onSwitchAccount } = await setupPendingConfirmation(
    'login.history.useDifferentAccount',
  )
  expect(onSwitchAccount).toHaveBeenCalledOnce()
  expect(onConfirm).not.toHaveBeenCalled()
})
