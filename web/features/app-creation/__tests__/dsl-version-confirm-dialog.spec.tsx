import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import DSLConfirmModal from '../dsl-version-confirm-dialog'

const versions = { importedVersion: '1.0.0', systemVersion: '2.0.0' }

describe('DSLConfirmModal', () => {
  it('shows the conflicting versions and reports a cancel as a close', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    const onConfirm = vi.fn()
    render(
      <DSLConfirmModal
        open
        versions={versions}
        onOpenChange={onOpenChange}
        onConfirm={onConfirm}
      />,
    )
    expect(screen.getByText('1.0.0')).toBeInTheDocument()
    expect(screen.getByText('2.0.0')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'app.newApp.Cancel' }))
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(
      false,
      expect.objectContaining({ reason: 'close-press' }),
    )
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('confirms without closing', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    const onConfirm = vi.fn()
    render(
      <DSLConfirmModal
        open
        versions={versions}
        onOpenChange={onOpenChange}
        onConfirm={onConfirm}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'app.newApp.Confirm' }))
    expect(onConfirm).toHaveBeenCalledOnce()
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  it('keeps the confirmation open on Escape while the confirmation is pending', () => {
    const onOpenChange = vi.fn()
    render(
      <DSLConfirmModal
        open
        confirmLoading
        versions={versions}
        onOpenChange={onOpenChange}
        onConfirm={vi.fn()}
      />,
    )
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' })
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  })
})
