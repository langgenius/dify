import type { ReactNode } from 'react'
import { render, screen } from '@testing-library/react'
import { Component as ContactsPage } from '../contacts.route'

const mockConfig = vi.hoisted(() => ({ ENABLE_HITL_IM: false }))

vi.mock('@/config', () => ({
  ENABLE_FEATURE_PREVIEW: true,
  get ENABLE_HITL_IM() {
    return mockConfig.ENABLE_HITL_IM
  },
}))

vi.mock('@/features/contacts/management/composition', () => ({
  ContactsManagementRuntimeProvider: ({ children }: { children: ReactNode }) => children,
}))

vi.mock('@/features/contacts/management/directory-page', () => ({
  ContactsDirectoryPage: () => <h1>Contacts directory</h1>,
}))

describe('Contacts route release gate', () => {
  beforeEach(() => {
    mockConfig.ENABLE_HITL_IM = false
  })

  it('rejects direct navigation before rendering the directory when HITL IM is not released', () => {
    render(<ContactsPage />)

    expect(screen.getByRole('heading', { name: '404' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Contacts directory' })).not.toBeInTheDocument()
  })

  it('opens the directory when HITL IM is released', () => {
    mockConfig.ENABLE_HITL_IM = true

    render(<ContactsPage />)

    expect(screen.getByRole('heading', { name: 'Contacts directory' })).toBeInTheDocument()
  })
})
