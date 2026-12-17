import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import VersionMismatchModal from '../version-mismatch-modal'

const versions = { importedVersion: '0.8.0', systemVersion: '1.0.0' }

function renderVersionMismatchDialog() {
  const user = userEvent.setup()
  const onClose = vi.fn()
  const onConfirm = vi.fn()
  render(
    <VersionMismatchModal isShow versions={versions} onClose={onClose} onConfirm={onConfirm} />,
  )
  const dialog = screen.getByRole('alertdialog', { name: 'app.newApp.appCreateDSLErrorTitle' })
  expect(within(dialog).getByText('0.8.0')).toBeInTheDocument()
  expect(within(dialog).getByText('1.0.0')).toBeInTheDocument()
  return { user, dialog, onClose, onConfirm }
}

it('shows the version mismatch and closes on Cancel without confirming', async () => {
  const { user, dialog, onClose, onConfirm } = renderVersionMismatchDialog()
  await user.click(within(dialog).getByRole('button', { name: 'app.newApp.Cancel' }))
  expect(onClose).toHaveBeenCalledOnce()
  expect(onConfirm).not.toHaveBeenCalled()
})

it('shows the version mismatch and confirms on Confirm', async () => {
  const { user, dialog, onConfirm } = renderVersionMismatchDialog()
  await user.click(within(dialog).getByRole('button', { name: 'app.newApp.Confirm' }))
  expect(onConfirm).toHaveBeenCalledOnce()
})

it('keeps a closed mismatch dialog out of the page', () => {
  render(
    <VersionMismatchModal
      isShow={false}
      versions={versions}
      onClose={vi.fn()}
      onConfirm={vi.fn()}
    />,
  )
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
})
