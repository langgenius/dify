import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import {
  createSheetHandle,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '@langgenius/dify-ui/sheet'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { LogColumnHeader, LogTable, LogTableHead, LogTableRow, LogTitleButton } from '../log-table'

function readTokenColor(tokenClass: string, property: 'color' | 'backgroundColor') {
  const probe = document.createElement('div')
  probe.className = tokenClass
  document.body.append(probe)
  const value = getComputedStyle(probe)[property]
  probe.remove()
  return value
}

type DemoRow = {
  id: string
  title: string
  note?: string
}

function DetachedLogTableDemo({ rows, selectedId }: { rows: DemoRow[]; selectedId?: string }) {
  const [logSheet] = useState(() => createSheetHandle<DemoRow>())

  return (
    <div style={{ width: 640, height: 240 }}>
      <LogTable label="Logs" page={1} limit={10}>
        <colgroup>
          <col className="w-40" />
          <col />
        </colgroup>
        <LogTableHead>
          <LogColumnHeader>Summary</LogColumnHeader>
          <LogColumnHeader>Details</LogColumnHeader>
        </LogTableHead>
        <tbody>
          {rows.map((row) => (
            <LogTableRow
              key={row.id}
              selected={selectedId === undefined ? undefined : selectedId === row.id}
            >
              <td>
                <LogTitleButton
                  value={row.title}
                  fallbackId={row.id}
                  render={<SheetTrigger handle={logSheet} payload={row} />}
                />
              </td>
              <td>
                {row.note && (
                  <Infotip>
                    <InfotipTrigger
                      iconVariant="information"
                      aria-label={`Info for ${row.title}`}
                    />
                    <InfotipContent aria-label={`Info for ${row.title}`}>{row.note}</InfotipContent>
                  </Infotip>
                )}
              </td>
            </LogTableRow>
          ))}
        </tbody>
      </LogTable>
      <Sheet handle={logSheet}>
        {({ payload }) => (
          <SheetContent>
            {payload && (
              <SheetHeader>
                <SheetTitle>{payload.title}</SheetTitle>
                <SheetHeaderCloseButton aria-label="Close" />
              </SheetHeader>
            )}
          </SheetContent>
        )}
      </Sheet>
    </div>
  )
}

it('lifts keyboard focus to the full row and keeps secondary row controls independently focusable', async () => {
  await page.viewport(800, 400)
  const screen = await render(
    <DetachedLogTableDemo
      rows={[
        { id: 'row-1', title: 'First conversation', note: 'Annotated' },
        { id: 'row-2', title: 'Second conversation' },
      ]}
    />,
  )

  const accentColor = readTokenColor('text-state-accent-solid', 'color')
  const firstRow = screen.getByRole('row', { name: /First conversation/ })
  const secondRow = screen.getByRole('row', { name: /Second conversation/ })
  const firstTrigger = screen.getByRole('button', { name: 'First conversation' })
  const secondaryButton = screen.getByRole('button', { name: 'Info for First conversation' })

  await expect.element(firstTrigger).toBeVisible()
  expect(getComputedStyle(firstRow.element()).outlineStyle).toBe('none')

  await userEvent.tab()
  await expect.element(firstTrigger).toHaveFocus()

  const focusedRowStyle = getComputedStyle(firstRow.element())
  expect(focusedRowStyle.outlineStyle).toBe('solid')
  expect(focusedRowStyle.outlineWidth).toBe('2px')
  expect(focusedRowStyle.outlineOffset).toBe('-2px')
  expect(focusedRowStyle.outlineColor).toBe(accentColor)
  expect(getComputedStyle(firstTrigger.element()).outlineStyle).toBe('none')
  expect(getComputedStyle(secondRow.element()).outlineStyle).toBe('none')

  const headerRect = screen
    .getByRole('columnheader', { name: 'Summary' })
    .element()
    .getBoundingClientRect()
  const firstRowRect = firstRow.element().getBoundingClientRect()
  expect(firstRowRect.top).toBeGreaterThanOrEqual(headerRect.bottom - 1)

  await userEvent.tab()
  await expect.element(secondaryButton).toHaveFocus()
  expect(getComputedStyle(firstRow.element()).outlineStyle).toBe('none')
  expect(getComputedStyle(secondaryButton.element()).outlineStyle).toBe('solid')
})

it('highlights the active row while its detached sheet is open without false positives from tooltips', async () => {
  await page.viewport(800, 400)
  const longTitle =
    'A very long truncated conversation title that overflows the narrow summary column'
  const screen = await render(
    <DetachedLogTableDemo
      rows={[
        { id: 'row-1', title: longTitle },
        { id: 'row-2', title: 'Second conversation' },
      ]}
    />,
  )

  const activeBg = readTokenColor('bg-background-default-hover', 'backgroundColor')
  const firstRow = screen.getByRole('row', { name: new RegExp(longTitle) })
  const secondRow = screen.getByRole('row', { name: /Second conversation/ })
  const firstTrigger = screen.getByRole('button', { name: longTitle })

  await expect.element(firstTrigger).toBeVisible()
  const firstRowElement = firstRow.element()
  const secondRowElement = secondRow.element()
  const restBg = getComputedStyle(secondRowElement).backgroundColor
  expect(activeBg).not.toBe(restBg)

  // Keyboard-focusing a truncated title opens its tooltip (data-popup-open) while the sheet is closed.
  await userEvent.tab()
  await expect.element(firstTrigger).toHaveFocus()
  await expect.element(screen.getByText(longTitle).nth(1)).toBeVisible()
  expect(getComputedStyle(firstRowElement).backgroundColor).toBe(restBg)

  // Opening the detached sheet highlights only the active row until dismissed.
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('dialog', { name: longTitle })).toBeVisible()
  expect(getComputedStyle(firstRowElement).backgroundColor).toBe(activeBg)
  expect(getComputedStyle(secondRowElement).backgroundColor).toBe(restBg)

  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(firstTrigger).toHaveFocus()
  expect(getComputedStyle(firstRowElement).backgroundColor).toBe(restBg)
  expect(getComputedStyle(firstRowElement).outlineStyle).toBe('solid')
})

it('supports explicit selected highlighting for URL-controlled rows without trigger activation', async () => {
  await page.viewport(800, 400)
  const screen = await render(
    <DetachedLogTableDemo
      selectedId="row-2"
      rows={[
        { id: 'row-1', title: 'First conversation' },
        { id: 'row-2', title: 'Second conversation' },
      ]}
    />,
  )

  const activeBg = readTokenColor('bg-background-default-hover', 'backgroundColor')
  const firstRow = screen.getByRole('row', { name: /First conversation/ })
  const secondRow = screen.getByRole('row', { name: /Second conversation/ })
  await expect.element(secondRow).toBeVisible()

  expect(getComputedStyle(secondRow.element()).backgroundColor).toBe(activeBg)
  expect(getComputedStyle(firstRow.element()).backgroundColor).not.toBe(activeBg)
})
