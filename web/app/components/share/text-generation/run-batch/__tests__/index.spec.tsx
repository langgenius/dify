import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RunBatch from '../index'

vi.mock('react-papaparse', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-papaparse')>()),
  useCSVDownloader: () => ({
    CSVDownloader: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    Type: { Link: 'link' },
  }),
}))

it('runs parsed CSV rows only after a file is accepted and the previous batch has finished', async () => {
  const user = userEvent.setup()
  const onSend = vi.fn()
  const props = { vars: [{ name: 'prompt' }], onSend }
  const { container, rerender } = render(<RunBatch {...props} isAllFinished />)
  const run = screen.getByRole('button', { name: 'share.generation.run' })
  expect(run).toBeDisabled()
  const rows = [['prompt'], ['First'], ['Second']]
  await user.upload(
    container.querySelector<HTMLInputElement>('input[type="file"]')!,
    new File(['prompt\nFirst\nSecond'], 'rows.csv', { type: 'text/csv' }),
  )
  await waitFor(() => expect(run).toBeEnabled())
  expect(screen.getByRole('button', { name: /rows/ })).toBeInTheDocument()
  await user.click(run)
  expect(onSend).toHaveBeenCalledExactlyOnceWith(rows)

  rerender(<RunBatch {...props} isAllFinished={false} />)
  expect(run).toBeDisabled()
  await user.click(run)
  expect(onSend).toHaveBeenCalledTimes(1)
  rerender(<RunBatch {...props} isAllFinished />)
  await user.click(run)
  expect(onSend).toHaveBeenLastCalledWith(rows)
  expect(onSend).toHaveBeenCalledTimes(2)
})
