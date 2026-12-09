import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Sidebar from '../categories'
import { AppCategories } from '../constants'

describe('Sidebar', () => {
  it('selects a category from the named radio group and starts a blank app', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    const onCreate = vi.fn()
    render(
      <Sidebar
        value="Cat A"
        categories={['Cat A']}
        onValueChange={onChange}
        onCreateFromBlank={onCreate}
      />,
    )

    const group = screen.getByRole('radiogroup', { name: 'app.newAppFromTemplate.byCategories' })
    expect(within(group).getByRole('radio', { name: 'Cat A' })).toBeChecked()
    const recommended = within(group).getByRole('radio', {
      name: 'app.newAppFromTemplate.sidebar.Recommended',
    })
    expect(recommended).not.toBeChecked()

    await user.click(recommended)
    expect(onChange).toHaveBeenCalledWith(AppCategories.RECOMMENDED, expect.anything())

    await user.click(screen.getByRole('button', { name: 'app.newApp.startFromBlank' }))
    expect(onCreate).toHaveBeenCalledOnce()
  })
})
