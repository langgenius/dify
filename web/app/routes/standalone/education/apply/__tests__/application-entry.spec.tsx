import { screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { createConsoleQueryWrapper, seedFeatures } from '@/test/console/query-data'
import { render } from '@/test/console/render'
import EducationApplyRoute from '../application-entry'

vi.mock('../application-form', () => ({
  default: ({ token }: { token: string }) => <div>Application form: {token}</div>,
}))

describe('EducationApplyRoute', () => {
  it('returns to home when the education plan is unavailable', () => {
    const { queryClient, wrapper } = createConsoleQueryWrapper()
    seedFeatures(queryClient, { education: { enabled: false } })

    render(
      <MemoryRouter initialEntries={['/education/apply?token=education-token']}>
        <Routes>
          <Route path="/" element={<div>Home</div>} />
          <Route
            path="/education/apply"
            element={<EducationApplyRoute token="education-token" />}
          />
        </Routes>
      </MemoryRouter>,
      { wrapper },
    )

    expect(screen.getByText('Home')).toBeInTheDocument()
  })

  it('renders the application form for a direct token URL', () => {
    const { queryClient, wrapper } = createConsoleQueryWrapper({
      educationStatus: { is_student: false },
    })
    seedFeatures(queryClient, {
      billing: { subscription: { plan: 'sandbox' } },
      education: { enabled: true },
    })

    render(<EducationApplyRoute token="education-token" />, { wrapper })

    expect(screen.getByText('Application form: education-token')).toBeInTheDocument()
  })
})
