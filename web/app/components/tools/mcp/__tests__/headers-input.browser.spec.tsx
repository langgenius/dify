import type { HeaderItem } from '../headers-input'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import HeadersInput from '../headers-input'

function Harness() {
  const [headers, setHeaders] = useState<HeaderItem[]>([
    { id: '1', key: 'Authorization', value: 'Bearer token' },
  ])
  return (
    <>
      <button type="button">Before headers</button>
      <HeadersInput headersItems={headers} onChange={setHeaders} />
    </>
  )
}

it('hides the delete action until its row has keyboard focus', async () => {
  const screen = await render(<Harness />)
  const remove = screen.getByRole('button', { name: 'common.operation.delete Authorization 1' })

  await screen.getByRole('button', { name: 'Before headers' }).click()
  expect(remove.element().checkVisibility({ opacityProperty: true })).toBe(false)

  await userEvent.tab()
  await userEvent.tab()
  await userEvent.tab()

  await expect.element(remove).toHaveFocus()
  expect(remove.element().checkVisibility({ opacityProperty: true })).toBe(true)
})
