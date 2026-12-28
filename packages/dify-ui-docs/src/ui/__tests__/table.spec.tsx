import { describe, expect, it } from 'vite-plus/test'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from '../table'

function WideTable({ columns, caption }: { columns: number; caption?: string }) {
  return (
    <div className="w-80">
      <Table>
        {caption && <TableCaption>{caption}</TableCaption>}
        <TableHead>
          <TableRow>
            {Array.from({ length: columns }, (_, index) => (
              <TableHeaderCell key={index} scope="col" className="min-w-40">
                Column {index + 1}
              </TableHeaderCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          <TableRow>
            {Array.from({ length: columns }, (_, index) => (
              <TableCell key={index}>Value</TableCell>
            ))}
          </TableRow>
        </TableBody>
      </Table>
    </div>
  )
}

describe('Table', () => {
  it('adds no tab stop while the table fits', async () => {
    await render(<WideTable columns={1} caption="Fits" />)
    await expect.element(page.getByRole('table', { name: 'Fits' })).toBeVisible()
    expect(page.getByRole('region').elements()).toHaveLength(0)
  })

  it('turns an overflowing table into a focusable region named by its caption', async () => {
    await render(<WideTable columns={6} caption="Props" />)
    const region = page.getByRole('region', { name: 'Props' })
    await expect.element(region).toHaveAttribute('tabindex', '0')
  })

  it('names an overflowing table without a caption from its column headers', async () => {
    await render(<WideTable columns={3} />)
    await expect
      .element(page.getByRole('region', { name: 'Table: Column 1, Column 2, Column 3' }))
      .toBeVisible()
  })
})
