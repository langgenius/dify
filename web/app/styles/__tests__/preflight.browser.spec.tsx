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

  it('preserves explicit HTML align attributes on th while still allowing utility overrides', async () => {
    const screen = await render(
      <div className="w-96">
        <table className="w-full">
          <thead>
            <tr>
              <th scope="col" align="right">
                Amount
              </th>
              <th scope="col" align="center">
                Status
              </th>
              <th scope="col" align="right" className="text-start">
                Override
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td align="right">10</td>
              <td align="center">OK</td>
              <td>raw</td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const amountHeader = screen.getByRole('columnheader', { name: 'Amount' })
    const statusHeader = screen.getByRole('columnheader', { name: 'Status' })
    const overrideHeader = screen.getByRole('columnheader', { name: 'Override' })
    const amountCell = screen.getByRole('cell', { name: '10' })
    const statusCell = screen.getByRole('cell', { name: 'OK' })

    await expect.element(amountHeader).toBeVisible()
    expect(getComputedStyle(amountHeader.element()).textAlign).toBe(
      getComputedStyle(amountCell.element()).textAlign,
    )
    expect(getComputedStyle(amountHeader.element()).textAlign).toMatch(/right/)
    expect(getComputedStyle(statusHeader.element()).textAlign).toBe(
      getComputedStyle(statusCell.element()).textAlign,
    )
    expect(getComputedStyle(statusHeader.element()).textAlign).toMatch(/center/)
    expect(getComputedStyle(overrideHeader.element()).textAlign).toBe('start')
  })

  it('follows RTL document direction like body cells', async () => {
    const screen = await render(
      <div dir="rtl" className="w-96">
        <table className="w-full">
          <thead>
            <tr>
              <th scope="col">
                <span>Name</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                <span>Alice</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const header = screen.getByRole('columnheader', { name: 'Name' })
    const cell = screen.getByRole('cell', { name: 'Alice' })
    const headerText = screen.getByText('Name')
    const cellText = screen.getByText('Alice')

    await expect.element(header).toBeVisible()
    expect(getComputedStyle(header.element()).textAlign).toBe(
      getComputedStyle(cell.element()).textAlign,
    )
    const headerRect = header.element().getBoundingClientRect()
    const headerTextRect = headerText.element().getBoundingClientRect()
    const cellTextRect = cellText.element().getBoundingClientRect()
    expect(Math.abs(headerTextRect.right - cellTextRect.right)).toBeLessThan(1)
    expect(headerTextRect.right).toBeGreaterThan(headerRect.left + headerRect.width / 2)
  })
})

describe('preflight table header font weight', () => {
  it('inherits font weight from ancestors instead of browser-default bold, while allowing utility overrides', async () => {
    const screen = await render(
      <div className="w-96">
        <table className="w-full font-normal">
          <thead className="font-medium">
            <tr>
              <th scope="col">Inherited</th>
              <th scope="col" className="font-bold">
                Bold
              </th>
              <th scope="col" className="font-normal">
                Normal
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Row header</th>
              <td>Cell</td>
              <td>Cell 2</td>
            </tr>
          </tbody>
        </table>
      </div>,
    )

    const inheritedHeader = screen.getByRole('columnheader', { name: 'Inherited' })
    const boldHeader = screen.getByRole('columnheader', { name: 'Bold' })
    const normalHeader = screen.getByRole('columnheader', { name: 'Normal' })
    const rowHeader = screen.getByRole('rowheader', { name: 'Row header' })
    const cell = screen.getByRole('cell', { name: 'Cell', exact: true })

    await expect.element(inheritedHeader).toBeVisible()
    expect(getComputedStyle(inheritedHeader.element()).fontWeight).toBe('500')
    expect(getComputedStyle(boldHeader.element()).fontWeight).toBe('700')
    expect(getComputedStyle(normalHeader.element()).fontWeight).toBe('400')
    expect(getComputedStyle(rowHeader.element()).fontWeight).toBe(
      getComputedStyle(cell.element()).fontWeight,
    )
  })
})
