import type { Credential } from '../../../declarations'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import CredentialItem from '../credential-item'

describe('CredentialItem', () => {
  const credential: Credential = {
    credential_id: 'cred-1',
    credential_name: 'Test API Key',
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('selects an enterprise credential when its badge is clicked', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    const enterpriseCredential = { ...credential, from_enterprise: true }

    render(<CredentialItem credential={enterpriseCredential} onSelect={onSelect} />)

    await user.click(screen.getByText('Enterprise'))

    expect(onSelect).toHaveBeenCalledOnce()
  })

  it('selects a credential with the keyboard and exposes its selected state', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()

    render(<CredentialItem credential={credential} onSelect={onSelect} isSelected />)

    const option = screen.getByRole('button', { name: 'Test API Key' })
    expect(option).toHaveAttribute('aria-pressed', 'true')
    await user.tab()
    expect(option).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledOnce()
  })

  it('keeps edit and delete reachable by keyboard without hovering', async () => {
    const user = userEvent.setup()
    const onEdit = vi.fn()
    const onDelete = vi.fn()

    render(<CredentialItem credential={credential} onEdit={onEdit} onDelete={onDelete} />)

    await user.tab()
    const editButton = screen.getByRole('button', { name: 'common.operation.edit' })
    expect(editButton).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onEdit).toHaveBeenCalledOnce()

    await user.tab()
    const deleteButton = screen.getByRole('button', { name: 'common.operation.delete' })
    expect(deleteButton).toHaveFocus()
    await user.keyboard(' ')
    expect(onDelete).toHaveBeenCalledOnce()
  })

  it('should not call onSelect when credential is unavailable', () => {
    const onSelect = vi.fn()

    render(
      <CredentialItem
        credential={{ ...credential, not_allowed_to_use: true }}
        onSelect={onSelect}
      />,
    )

    fireEvent.click(screen.getByText('Test API Key'))

    expect(onSelect).not.toHaveBeenCalled()
  })

  it('keeps a delete action that is not allowed focusable and explains why', async () => {
    const user = userEvent.setup()
    const onDelete = vi.fn()

    render(
      <CredentialItem
        credential={credential}
        onDelete={onDelete}
        deleteDisabledReason="Cannot remove selected"
      />,
    )

    const deleteButton = screen.getByRole('button', { name: 'common.operation.delete' })

    expect(deleteButton).toHaveAttribute('aria-disabled', 'true')
    await user.tab()
    expect(deleteButton).toHaveFocus()
    expect(await screen.findByText('Cannot remove selected')).toBeInTheDocument()
    await user.click(deleteButton)

    expect(onDelete).not.toHaveBeenCalled()
  })

  it('shows no actions the caller did not provide', () => {
    render(<CredentialItem credential={credential} />)

    expect(screen.getByText('Test API Key')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  // disabled=true guards: clicks on the item row and on delete should both be no-ops
  it('should not call onSelect when disabled=true and item is clicked', () => {
    const onSelect = vi.fn()

    render(<CredentialItem credential={credential} disabled onSelect={onSelect} />)

    fireEvent.click(screen.getByText('Test API Key'))

    expect(onSelect).not.toHaveBeenCalled()
  })

  it('should not call onDelete when disabled=true and delete button is clicked', () => {
    const onDelete = vi.fn()

    render(<CredentialItem credential={credential} disabled onDelete={onDelete} />)

    const deleteButton = screen.getByRole('button', { name: 'common.operation.delete' })
    expect(deleteButton).toBeDisabled()
    fireEvent.click(deleteButton)

    expect(onDelete).not.toHaveBeenCalled()
  })
})
