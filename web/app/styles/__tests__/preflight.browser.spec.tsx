import { render } from 'vitest-browser-react'

describe('preflight table header alignment', () => {
  it('inherits horizontal alignment from ancestors instead of browser-default centering, while allowing utility overrides', async () => {
    const screen = await render(
      <div className="w-96">
        <table className="w-full">
          <thead className="text-start">
            <tr>
              <th scope="col">Name</th>
              <th scope="col" className="text-center">
                Select
              </th>
              <th scope="col" className="text-end">
                Amount
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Alice</td>
              <td>x</td>
              <td>10</td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const nameHeader = screen.getByRole('columnheader', { name: 'Name' })
    const selectHeader = screen.getByRole('columnheader', { name: 'Select' })
    const amountHeader = screen.getByRole('columnheader', { name: 'Amount' })

    await expect.element(nameHeader).toBeVisible()
    expect(getComputedStyle(nameHeader.element()).textAlign).toBe('start')
    expect(getComputedStyle(selectHeader.element()).textAlign).toBe('center')
    expect(getComputedStyle(amountHeader.element()).textAlign).toBe('end')
  })

  it('inherits alignment from plain tables without explicit text-align on thead', async () => {
    const screen = await render(
      <div className="w-96">
        <table className="w-full">
          <thead>
            <tr>
              <th scope="col">Parameter</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>value</td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const header = screen.getByRole('columnheader', { name: 'Parameter' })
    const cell = screen.getByRole('cell', { name: 'value' })

    await expect.element(header).toBeVisible()
    expect(getComputedStyle(header.element()).textAlign).toBe(
      getComputedStyle(cell.element()).textAlign,
    )
  })

  it('propagates non-start alignment from ancestor table or thead via inheritance', async () => {
    const screen = await render(
      <div className="w-96">
        <table className="w-full">
          <thead className="text-end">
            <tr>
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>42</td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const header = screen.getByRole('columnheader', { name: 'Total' })
    await expect.element(header).toBeVisible()
    expect(getComputedStyle(header.element()).textAlign).toBe('end')
  })
})
