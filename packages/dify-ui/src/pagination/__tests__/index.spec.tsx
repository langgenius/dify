import type { PaginationProps } from '../index'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPage,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
  PaginationSkeleton,
} from '../index'

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

function expectRectsNotOverlapping(rects: DOMRect[]) {
  for (let i = 0; i < rects.length; i++) {
    for (let j = i + 1; j < rects.length; j++) {
      const a = rects[i]!
      const b = rects[j]!
      const separated =
        a.right <= b.left + 0.5 ||
        b.right <= a.left + 0.5 ||
        a.bottom <= b.top + 0.5 ||
        b.bottom <= a.top + 0.5

      expect(separated).toBe(true)
    }
  }
}

function getRenderedPageNumbers(container: HTMLElement) {
  return Array.from(container.querySelectorAll('ol button'), (button) => Number(button.textContent))
}

async function renderPagination({
  page = 2,
  totalPages = 200,
  onPageChange = vi.fn(),
  pageSize = 25,
  onPageSizeChange = vi.fn(),
  siblingCount,
  boundaryCount,
  labels,
  showPageSize = true,
}: {
  page?: number
  totalPages?: number
  onPageChange?: (page: number) => void
  pageSize?: number
  onPageSizeChange?: (pageSize: number) => void
  siblingCount?: number
  boundaryCount?: number
  labels?: PaginationProps['labels']
  showPageSize?: boolean
} = {}) {
  const screen = await render(
    <div className="w-236">
      <Pagination
        page={page}
        totalPages={totalPages}
        onPageChange={onPageChange}
        siblingCount={siblingCount}
        boundaryCount={boundaryCount}
        labels={labels}
        data-testid="pagination"
      >
        <PaginationContent data-testid="content">
          <PaginationNavigation data-testid="controls">
            <PaginationPrevious />
            <PaginationPageJump />
            <PaginationNext />
          </PaginationNavigation>
          <PaginationPageList data-testid="pages" />
          {showPageSize && (
            <PaginationPageSize
              value={pageSize}
              options={[10, 25, 50]}
              onValueChange={onPageSizeChange}
            />
          )}
        </PaginationContent>
      </Pagination>
    </div>,
  )

  return {
    screen,
    onPageChange,
    onPageSizeChange,
  }
}

describe('Pagination primitive', () => {
  it('renders the pagination structure with semantic navigation', async () => {
    const { screen } = await renderPagination()

    await expect.element(screen.getByRole('navigation', { name: 'Pagination' })).toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Previous page' })).toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Next page' })).toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
      .toHaveTextContent('2/200')
    await expect
      .element(screen.getByRole('button', { name: 'Page 2, current page' }))
      .toHaveAttribute('aria-current', 'page')
    await expect
      .element(screen.getByRole('button', { name: 'Page 2, current page' }))
      .not.toHaveAttribute('aria-pressed')
    await expect.element(screen.getByText('…')).toBeInTheDocument()
    await expect
      .element(screen.getByRole('radiogroup', { name: 'Items per page' }))
      .toBeInTheDocument()
  })

  it('uses one-based page changes for previous, next, and page buttons', async () => {
    const { screen, onPageChange } = await renderPagination({ page: 100 })

    await screen.getByRole('button', { name: 'Previous page' }).click()
    await screen.getByRole('button', { name: 'Next page' }).click()
    await screen.getByRole('button', { name: 'Go to page 1', exact: true }).click()

    expect(onPageChange).toHaveBeenNthCalledWith(1, 99)
    expect(onPageChange).toHaveBeenNthCalledWith(2, 101)
    expect(onPageChange).toHaveBeenNthCalledWith(3, 1)
  })

  it('does not report a page change when the current page is activated', async () => {
    const { screen, onPageChange } = await renderPagination({ page: 4 })

    await screen.getByRole('button', { name: 'Page 4, current page' }).click()

    expect(onPageChange).not.toHaveBeenCalled()
  })

  it.each([
    ['near the start', 2, [1, 2, 3, 4, 5, 200], 1],
    ['in the middle', 100, [1, 99, 100, 101, 200], 2],
    ['near the end', 199, [1, 196, 197, 198, 199, 200], 1],
  ])('keeps a compact page window %s', async (_position, page, expectedPages, expectedEllipses) => {
    const { screen } = await renderPagination({ page })

    expect(getRenderedPageNumbers(screen.container)).toEqual(expectedPages)
    expect(screen.container.querySelectorAll('ol [aria-hidden="true"]')).toHaveLength(
      expectedEllipses,
    )
  })

  it('uses sibling and boundary counts as the page range contract', async () => {
    const { screen } = await renderPagination({
      page: 100,
      siblingCount: 0,
      boundaryCount: 2,
    })

    expect(getRenderedPageNumbers(screen.container)).toEqual([1, 2, 100, 199, 200])
  })

  it('disables previous at the first page', async () => {
    const { screen } = await renderPagination({ page: 1, totalPages: 10 })

    await expect.element(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled()
  })

  it('disables next at the last page', async () => {
    const { screen } = await renderPagination({ page: 10, totalPages: 10 })

    await expect.element(screen.getByRole('button', { name: 'Next page' })).toBeDisabled()
  })

  it('clamps invalid root page values without exposing invalid state', async () => {
    const { screen } = await renderPagination({ page: 999, totalPages: 10 })

    await expect
      .element(screen.getByRole('button', { name: 'Page 10, current page' }))
      .toHaveAttribute('aria-current', 'page')
  })

  it.each([
    ['zero', 0],
    ['negative', -3],
    ['non-finite', Number.NaN],
  ])('renders nothing when totalPages is %s', async (_name, totalPages) => {
    const renderNav = vi.fn(() => <nav />)
    const renderPageList = vi.fn(() => <ol />)

    const screen = await render(
      <Pagination page={1} totalPages={totalPages} onPageChange={vi.fn()} render={renderNav}>
        <PaginationContent>
          <PaginationNavigation>
            <PaginationPrevious />
            <PaginationPageJump />
            <PaginationNext />
          </PaginationNavigation>
          <PaginationPageList render={renderPageList} />
        </PaginationContent>
      </Pagination>,
    )

    expect(screen.container.querySelector('nav')).not.toBeInTheDocument()
    expect(renderNav).not.toHaveBeenCalled()
    expect(renderPageList).not.toHaveBeenCalled()
  })

  it('switches the page summary into a selected labelled number field', async () => {
    const { screen } = await renderPagination()

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()

    await expect.element(screen.getByRole('textbox', { name: 'Page number' })).toBeInTheDocument()
    const input = asHTMLElement(
      screen.getByRole('textbox', { name: 'Page number' }).element(),
    ) as HTMLInputElement

    await expect.element(screen.getByRole('textbox', { name: 'Page number' })).toHaveValue('2')
    expect(input.parentElement?.parentElement?.parentElement).toHaveAttribute(
      'data-page-summary',
      '2/200',
    )
    await vi.waitFor(() => {
      expect(input.selectionStart).toBe(0)
      expect(input.selectionEnd).toBe(1)
    })
  })

  it('returns to the summary button when the page input loses focus', async () => {
    const { screen } = await renderPagination()

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    await expect.element(screen.getByRole('textbox', { name: 'Page number' })).toBeInTheDocument()
    asHTMLElement(screen.getByRole('textbox', { name: 'Page number' }).element()).blur()

    await expect
      .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
      .toBeInTheDocument()
  })

  it.each([
    {
      name: 'Enter and restores summary focus',
      key: 'Enter',
      focusedButton: '2/200: Edit page number',
    },
    { name: 'Tab and moves focus forward', key: 'Tab', focusedButton: 'Next page' },
  ])('commits the edited page with $name', async ({ key, focusedButton }) => {
    const { screen, onPageChange } = await renderPagination()

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await input.fill('7')
    await expect.element(input).toHaveFocus()
    const inputElement = input.element()
    expect(onPageChange).not.toHaveBeenCalled()

    await userEvent.keyboard(`{${key}}`)

    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(7)
    await expect.element(screen.getByRole('button', { name: focusedButton })).toHaveFocus()
    expect(inputElement).not.toBeInTheDocument()
  })

  it('commits the edited page without interrupting an outside button click', async () => {
    const onPageChange = vi.fn()
    const onClick = vi.fn()
    const screen = await render(
      <React.Fragment>
        <Pagination page={2} totalPages={200} onPageChange={onPageChange}>
          <PaginationPageJump />
        </Pagination>
        <button type="button" onClick={onClick}>
          Outside action
        </button>
      </React.Fragment>,
    )

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await input.fill('7')
    await expect.element(input).toHaveFocus()
    expect(onPageChange).not.toHaveBeenCalled()
    expect(onClick).not.toHaveBeenCalled()

    const outsideButton = screen.getByRole('button', { name: 'Outside action' })
    await outsideButton.click()

    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(7)
    expect(onClick).toHaveBeenCalledOnce()
    await expect.element(outsideButton).toHaveFocus()
    await expect
      .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
      .toBeInTheDocument()
  })

  it('cancels the page input editing mode with Escape', async () => {
    const { screen, onPageChange } = await renderPagination()

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await input.fill('7')
    await expect.element(input).toHaveFocus()

    await userEvent.keyboard('{Escape}')

    const summaryButton = screen.getByRole('button', {
      name: '2/200: Edit page number',
    })
    await expect.element(summaryButton).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(document.activeElement).toBe(summaryButton.element())
    })
    expect(onPageChange).not.toHaveBeenCalled()
  })

  it.each([
    {
      name: 'ArrowUp with Enter',
      stepKeys: ['{ArrowUp}'],
      expectedValue: '3',
      commitKey: 'Enter' as const,
      expectedPage: 3,
      focusedButton: '2/200: Edit page number',
    },
    {
      name: 'ArrowDown with Tab',
      stepKeys: ['{ArrowDown}'],
      expectedValue: '1',
      commitKey: 'Tab' as const,
      expectedPage: 1,
      focusedButton: 'Next page',
    },
    {
      name: 'End with Enter',
      stepKeys: ['{End}'],
      expectedValue: '200',
      commitKey: 'Enter' as const,
      expectedPage: 200,
      focusedButton: '2/200: Edit page number',
    },
    {
      name: 'Home after End with Enter',
      stepKeys: ['{End}', '{Home}'],
      expectedValue: '1',
      commitKey: 'Enter' as const,
      expectedPage: 1,
      focusedButton: '2/200: Edit page number',
    },
  ])(
    'keeps editing while stepping $name and commits once',
    async ({ stepKeys, expectedValue, commitKey, expectedPage, focusedButton }) => {
      const { screen, onPageChange } = await renderPagination({ page: 2, totalPages: 200 })

      await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
      const input = screen.getByRole('textbox', { name: 'Page number' })
      await expect.element(input).toHaveFocus()

      for (const key of stepKeys) {
        await userEvent.keyboard(key)
        await expect.element(input).toHaveFocus()
      }

      await expect.element(input).toHaveValue(expectedValue)
      expect(onPageChange).not.toHaveBeenCalled()

      await userEvent.keyboard(`{${commitKey}}`)

      expect(onPageChange).toHaveBeenCalledExactlyOnceWith(expectedPage)
      await expect.element(screen.getByRole('button', { name: focusedButton })).toHaveFocus()
    },
  )

  it('commits a keyboard-stepped page on outside button click without interrupting the click', async () => {
    const onPageChange = vi.fn()
    const onOutsideClick = vi.fn()
    const screen = await render(
      <React.Fragment>
        <Pagination page={2} totalPages={200} onPageChange={onPageChange}>
          <PaginationPageJump />
        </Pagination>
        <button type="button" onClick={onOutsideClick}>
          Outside action
        </button>
      </React.Fragment>,
    )

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')
    await expect.element(input).toHaveFocus()
    expect(onPageChange).not.toHaveBeenCalled()

    const outsideButton = screen.getByRole('button', { name: 'Outside action' })
    await outsideButton.click()

    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(3)
    expect(onOutsideClick).toHaveBeenCalledOnce()
    await expect.element(outsideButton).toHaveFocus()
  })

  it('cancels a keyboard-stepped page with Escape without committing', async () => {
    const { screen, onPageChange } = await renderPagination({ page: 2, totalPages: 200 })

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')
    await expect.element(input).toHaveFocus()

    await userEvent.keyboard('{Escape}')

    await expect
      .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
      .toHaveFocus()
    expect(onPageChange).not.toHaveBeenCalled()
  })

  it('commits typed input after keyboard stepping and ignores invalid partial input', async () => {
    const onPageChange = vi.fn()
    const { screen } = await renderPagination({ page: 2, totalPages: 200, onPageChange })

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')
    await input.fill('9')
    await userEvent.keyboard('{Enter}')
    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(9)

    onPageChange.mockClear()

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const secondInput = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(secondInput).toHaveValue('3')
    await secondInput.fill('.')
    await expect.element(secondInput).toHaveValue('.')
    await userEvent.keyboard('{Enter}')

    expect(onPageChange).not.toHaveBeenCalled()
    await expect
      .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
      .toHaveFocus()
  })

  it('preserves a keyboard-stepped page when an unparseable paste is ignored', async () => {
    const onPageChange = vi.fn()
    const { screen } = await renderPagination({ page: 2, totalPages: 200, onPageChange })

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')

    const inputElement = asHTMLElement(input.element()) as HTMLInputElement
    inputElement.select()
    const clipboardData = new DataTransfer()
    clipboardData.setData('text/plain', 'abc')
    inputElement.dispatchEvent(
      new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData }),
    )

    await expect.element(input).toHaveValue('3')
    await userEvent.keyboard('{Enter}')
    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(3)
  })

  it('steps integers with Alt+ArrowUp and formats page numbers >= 1000 without grouping commas', async () => {
    const { screen, onPageChange } = await renderPagination({ page: 1000, totalPages: 2000 })

    await screen.getByRole('button', { name: '1000/2000: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await expect.element(input).toHaveValue('1000')

    await userEvent.keyboard('{Alt>}{ArrowUp}{/Alt}')
    await expect.element(input).toHaveValue('1001')
    await expect.element(input).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    expect(onPageChange).toHaveBeenCalledExactlyOnceWith(1001)
  })

  it.each([
    { name: 'isComposing', init: { isComposing: true } },
    { name: 'keyCode 229', init: { keyCode: 229 } },
  ])('keeps editing active during IME composition ($name)', async ({ init }) => {
    const { screen, onPageChange } = await renderPagination({ page: 2, totalPages: 200 })

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await input.fill('7')
    const inputElement = asHTMLElement(input.element())

    inputElement.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...init }),
    )
    inputElement.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true, ...init }),
    )

    await expect.element(input).toBeInTheDocument()
    expect(onPageChange).not.toHaveBeenCalled()
  })

  it('starts over from the new page when the page changes while editing', async () => {
    const onPageChange = vi.fn()
    const renderJump = (page: number) => (
      <Pagination page={page} totalPages={200} onPageChange={onPageChange}>
        <PaginationPageJump />
      </Pagination>
    )
    const screen = await render(renderJump(2))

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')

    // The stepped value must not survive as a pending commit when it matches the new page.
    await screen.rerender(renderJump(3))
    await expect.element(input).toHaveValue('3')
    await expect.element(input).toHaveFocus()
    await userEvent.keyboard('{Enter}')

    await expect
      .element(screen.getByRole('button', { name: '3/200: Edit page number' }))
      .toHaveFocus()
    expect(onPageChange).not.toHaveBeenCalled()
  })

  it('exits edit mode without committing when PaginationPageJump becomes disabled', async () => {
    const onPageChange = vi.fn()
    const renderJump = (disabled: boolean) => (
      <Pagination page={2} totalPages={200} onPageChange={onPageChange}>
        <PaginationPageJump disabled={disabled} focusableWhenDisabled={disabled} />
      </Pagination>
    )

    const screen = await render(renderJump(false))

    await screen.getByRole('button', { name: '2/200: Edit page number' }).click()
    const input = screen.getByRole('textbox', { name: 'Page number' })
    await userEvent.keyboard('{ArrowUp}')
    await expect.element(input).toHaveValue('3')
    await expect.element(input).toHaveFocus()

    await screen.rerender(renderJump(true))

    const summary = screen.getByRole('button', { name: '2/200: Edit page number' })
    await expect.element(summary).toBeDisabled()
    await expect
      .element(screen.getByRole('textbox', { name: 'Page number' }))
      .not.toBeInTheDocument()
    expect(onPageChange).not.toHaveBeenCalled()

    // Re-enabling should stay in summary mode instead of re-entering edit mode.
    await screen.rerender(renderJump(false))
    await expect.element(summary).toBeEnabled()
    await expect
      .element(screen.getByRole('textbox', { name: 'Page number' }))
      .not.toBeInTheDocument()
  })

  it('applies disabled cursor and suppresses hover feedback on disabled PaginationPageJump and PaginationPage', async () => {
    const onPageChange = vi.fn()
    const screen = await render(
      <Pagination page={2} totalPages={5} onPageChange={onPageChange}>
        <PaginationContent>
          <PaginationNavigation>
            <PaginationPageJump disabled focusableWhenDisabled />
          </PaginationNavigation>
          <ol className="flex list-none gap-1">
            <li>
              <PaginationPage page={2} disabled focusableWhenDisabled />
            </li>
            <li>
              <PaginationPage page={3} disabled focusableWhenDisabled />
            </li>
          </ol>
        </PaginationContent>
      </Pagination>,
    )

    const jump = screen.getByRole('button', { name: '2/5: Edit page number' })
    const currentPage = screen.getByRole('button', { name: 'Page 2, current page' })
    const otherPage = screen.getByRole('button', { name: 'Go to page 3' })

    await expect.element(jump).toBeDisabled()
    await expect.element(currentPage).toBeDisabled()
    await expect.element(otherPage).toBeDisabled()

    const jumpElement = asHTMLElement(jump.element())
    const otherPageElement = asHTMLElement(otherPage.element())
    const restJumpBg = getComputedStyle(jumpElement).backgroundColor
    const restOtherPageBg = getComputedStyle(otherPageElement).backgroundColor

    await userEvent.hover(jump)
    expect(getComputedStyle(jumpElement).cursor).toBe('not-allowed')
    expect(getComputedStyle(jumpElement).backgroundColor).toBe(restJumpBg)

    await jump.click({ force: true })
    await expect
      .element(screen.getByRole('textbox', { name: 'Page number' }))
      .not.toBeInTheDocument()

    await userEvent.hover(otherPage)
    expect(getComputedStyle(otherPageElement).cursor).toBe('not-allowed')
    expect(getComputedStyle(otherPageElement).backgroundColor).toBe(restOtherPageBg)

    await otherPage.click({ force: true })
    expect(onPageChange).not.toHaveBeenCalled()
  })

  it('keeps PaginationPageSize visual label aria-hidden and omits empty labels', async () => {
    const screen = await render(
      <React.Fragment>
        <PaginationPageSize
          value={25}
          options={[10, 25, 50]}
          onValueChange={vi.fn()}
          label="Rows per page"
          aria-label="Rows per page"
        />
        <div data-testid="null-label">
          <PaginationPageSize
            value={25}
            options={[10, 25, 50]}
            onValueChange={vi.fn()}
            label={null}
            aria-label="Null label"
          />
        </div>
        <div data-testid="empty-label">
          <PaginationPageSize
            value={25}
            options={[10, 25, 50]}
            onValueChange={vi.fn()}
            label=""
            aria-label="Empty label"
          />
        </div>
        <div data-testid="false-label">
          <PaginationPageSize
            value={25}
            options={[10, 25, 50]}
            onValueChange={vi.fn()}
            label={false}
            aria-label="False label"
          />
        </div>
      </React.Fragment>,
    )

    await expect.element(screen.getByText('Rows per page')).toHaveAttribute('aria-hidden', 'true')
    await expect
      .element(screen.getByRole('radiogroup', { name: 'Rows per page' }))
      .toBeInTheDocument()
    // Standalone PaginationPageSize keeps its label inside its own bounds rather than overflowing start-side.
    const standaloneRoot = screen.getByText('Rows per page').element().parentElement as HTMLElement
    expect(
      screen.getByText('Rows per page').element().getBoundingClientRect().left,
    ).toBeGreaterThanOrEqual(standaloneRoot.getBoundingClientRect().left - 0.5)

    for (const [testId, name] of [
      ['null-label', 'Null label'],
      ['empty-label', 'Empty label'],
      ['false-label', 'False label'],
    ] as const) {
      const wrapper = screen.getByTestId(testId).element().firstElementChild as HTMLElement
      expect(wrapper.children).toHaveLength(1)
      expect(wrapper.firstElementChild).toBe(screen.getByRole('radiogroup', { name }).element())
    }
  })

  it.each([600, 500, 360])(
    'prevents PaginationContent and PaginationSkeleton parts from overlapping at %dpx container width',
    async (containerWidth) => {
      const screen = await render(
        <div data-testid="wrapper" style={{ width: containerWidth }}>
          <Pagination page={100} totalPages={200} onPageChange={vi.fn()}>
            <PaginationContent>
              <PaginationNavigation data-testid="nav">
                <PaginationPrevious />
                <PaginationPageJump />
                <PaginationNext />
              </PaginationNavigation>
              <PaginationPageList data-testid="list" />
              <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={vi.fn()} />
            </PaginationContent>
          </Pagination>
          <PaginationSkeleton data-testid="skeleton" />
        </div>,
      )

      const wrapperRect = screen.getByTestId('wrapper').element().getBoundingClientRect()
      const navRect = screen.getByTestId('nav').element().getBoundingClientRect()
      const listRect = screen.getByTestId('list').element().getBoundingClientRect()
      const pageSizeRect = screen
        .getByRole('radiogroup', { name: 'Items per page' })
        .element()
        .getBoundingClientRect()

      expectRectsNotOverlapping([navRect, listRect, pageSizeRect])
      for (const rect of [navRect, listRect, pageSizeRect]) {
        expect(rect.left).toBeGreaterThanOrEqual(wrapperRect.left - 0.5)
        expect(rect.right).toBeLessThanOrEqual(wrapperRect.right + 0.5)
      }
      // Visual reading order matches DOM/focus order: navigation -> page list -> page size.
      expect(listRect.top >= navRect.bottom - 0.5 || listRect.left >= navRect.right - 0.5).toBe(
        true,
      )
      expect(
        pageSizeRect.top >= listRect.bottom - 0.5 || pageSizeRect.left >= listRect.right - 0.5,
      ).toBe(true)

      const skeletonContent = screen.getByTestId('skeleton').element()
        .firstElementChild as HTMLElement
      const skeletonParts = Array.from(skeletonContent.children, (child) =>
        child.getBoundingClientRect(),
      )
      expect(skeletonParts).toHaveLength(3)
      expectRectsNotOverlapping(skeletonParts)
    },
  )

  it('keeps PaginationContent on a single centered row in wide containers', async () => {
    const { screen } = await renderPagination({ page: 100, totalPages: 200 })

    const navRect = screen.getByTestId('controls').element().getBoundingClientRect()
    const listRect = screen.getByTestId('pages').element().getBoundingClientRect()
    const pageSizeRect = screen
      .getByRole('radiogroup', { name: 'Items per page' })
      .element()
      .getBoundingClientRect()

    expectRectsNotOverlapping([navRect, listRect, pageSizeRect])
    // All three groups stay vertically aligned on one row at desktop width.
    expect(
      Math.abs(navRect.top + navRect.height / 2 - (listRect.top + listRect.height / 2)),
    ).toBeLessThan(2)
    expect(
      Math.abs(pageSizeRect.top + pageSizeRect.height / 2 - (listRect.top + listRect.height / 2)),
    ).toBeLessThan(2)
  })

  it.each([
    {
      name: 'at 728px with default siblingCount',
      width: 728,
      siblingCount: 1,
      label: 'Artikel pro Seite',
    },
    {
      name: 'at 820px with wider siblingCount=3',
      width: 820,
      siblingCount: 3,
      label: 'A long localized page size label',
    },
  ])(
    'keeps a long localized PaginationPageSize hover label from overlapping PaginationPageList $name',
    async ({ width, siblingCount, label }) => {
      const screen = await render(
        <div style={{ width }}>
          <Pagination
            page={100}
            totalPages={200}
            siblingCount={siblingCount}
            onPageChange={vi.fn()}
            labels={{ perPage: label }}
          >
            <PaginationContent>
              <PaginationNavigation data-testid="nav">
                <PaginationPrevious />
                <PaginationPageJump />
                <PaginationNext />
              </PaginationNavigation>
              <PaginationPageList data-testid="list" />
              <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={vi.fn()} />
            </PaginationContent>
          </Pagination>
        </div>,
      )

      const pageSizeGroup = screen.getByRole('radiogroup', { name: label })
      await userEvent.hover(pageSizeGroup)

      const labelElement = screen.getByText(label)
      await expect.element(labelElement).toBeVisible()
      expectRectsNotOverlapping([
        screen.getByTestId('nav').element().getBoundingClientRect(),
        screen.getByTestId('list').element().getBoundingClientRect(),
        labelElement.element().getBoundingClientRect(),
        pageSizeGroup.element().getBoundingClientRect(),
      ])
    },
  )

  it('uses required single-choice semantics for page size', async () => {
    const { screen, onPageSizeChange } = await renderPagination()

    await expect
      .element(screen.getByRole('radio', { name: '25' }))
      .toHaveAttribute('aria-checked', 'true')

    await screen.getByRole('radio', { name: '50' }).click()

    expect(onPageSizeChange).toHaveBeenCalledWith(50)
  })

  it('applies localized root labels across composed controls and lets parts override them', async () => {
    const screen = await render(
      <Pagination
        page={2}
        totalPages={5}
        onPageChange={vi.fn()}
        labels={{
          previous: 'Prev',
          next: 'Forward',
          editPageNumber: (page, totalPages) => `${page}/${totalPages}: Change page`,
          pageNumberInput: 'Jump to page',
          perPage: 'Rows per page',
          goToPage: (page) => `Open page ${page}`,
          currentPage: (page) => `Current page ${page}`,
        }}
      >
        <PaginationContent>
          <PaginationNavigation>
            <PaginationPrevious aria-label="Older items" />
            <PaginationPageJump />
            <PaginationNext />
          </PaginationNavigation>
          <PaginationPageList />
          <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={vi.fn()} />
        </PaginationContent>
      </Pagination>,
    )

    await expect.element(screen.getByRole('button', { name: 'Older items' })).toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Forward' })).toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: '2/5: Change page' }))
      .toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Current page 2' })).toBeInTheDocument()
    await expect.element(screen.getByRole('button', { name: 'Open page 3' })).toBeInTheDocument()
    await expect
      .element(screen.getByRole('radiogroup', { name: 'Rows per page' }))
      .toBeInTheDocument()
    await expect.element(screen.getByText('Rows per page')).toBeInTheDocument()

    await screen.getByRole('button', { name: '2/5: Change page' }).click()
    await expect.element(screen.getByRole('textbox', { name: 'Jump to page' })).toBeInTheDocument()
  })

  it('supports PaginationPageSize outside Pagination with default labels', async () => {
    const onValueChange = vi.fn()
    const screen = await render(
      <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={onValueChange} />,
    )

    await expect
      .element(screen.getByRole('radiogroup', { name: 'Items per page' }))
      .toBeInTheDocument()
    await screen.getByRole('radio', { name: '50' }).click()
    expect(onValueChange).toHaveBeenCalledWith(50)
  })

  it('allows custom page rendering while keeping the shared context', async () => {
    const onPageChange = vi.fn()
    const screen = await render(
      <Pagination page={3} totalPages={5} onPageChange={onPageChange}>
        <ol>
          <li>
            <PaginationPage page={4}>Four</PaginationPage>
          </li>
        </ol>
      </Pagination>,
    )

    const pageButton = screen.getByRole('button', { name: 'Go to page 4' })
    await expect.element(pageButton).toHaveAttribute('type', 'button')
    await pageButton.click()

    expect(onPageChange).toHaveBeenCalledWith(4)
  })

  it('defaults native button controls to type="button"', async () => {
    const { screen } = await renderPagination({ page: 2, totalPages: 5 })

    await expect
      .element(screen.getByRole('button', { name: 'Previous page' }))
      .toHaveAttribute('type', 'button')
    await expect
      .element(screen.getByRole('button', { name: 'Next page' }))
      .toHaveAttribute('type', 'button')
    await expect
      .element(screen.getByRole('button', { name: '2/5: Edit page number' }))
      .toHaveAttribute('type', 'button')
    await expect
      .element(screen.getByRole('button', { name: 'Go to page 3' }))
      .toHaveAttribute('type', 'button')
  })

  it('omits type on non-native button control renders', async () => {
    const screen = await render(
      <Pagination page={2} totalPages={5} onPageChange={vi.fn()}>
        <PaginationPrevious nativeButton={false} render={<span />} />
        <PaginationPageJump nativeButton={false} render={<span />} />
        <PaginationNext nativeButton={false} render={<span />} />
        <PaginationPage page={3} nativeButton={false} render={<span />} />
      </Pagination>,
    )

    for (const name of ['Previous page', '2/5: Edit page number', 'Next page', 'Go to page 3']) {
      const control = screen.getByRole('button', { name })
      expect(control.element().tagName).toBe('SPAN')
      await expect.element(control).toHaveAttribute('role', 'button')
      await expect.element(control).not.toHaveAttribute('type')
    }
  })

  it('renders a non-interactive loading skeleton', async () => {
    const screen = await render(<PaginationSkeleton data-testid="skeleton" />)

    await expect.element(screen.getByTestId('skeleton')).toHaveAttribute('aria-hidden', 'true')
  })
})

it('keeps the public page-jump ref usable after editing and focus restoration', async () => {
  const ref = React.createRef<HTMLButtonElement>()
  const screen = await render(
    <Pagination page={2} totalPages={10} onPageChange={() => {}}>
      <PaginationPageJump ref={ref} />
    </Pagination>,
  )

  expect(ref.current).toBe(screen.getByRole('button').element())
  ref.current?.focus()
  await expect.element(screen.getByRole('button')).toHaveFocus()
  await screen.getByRole('button').click()
  await expect.element(screen.getByRole('textbox', { name: 'Page number' })).toHaveFocus()
  expect(ref.current).toBeNull()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('button')).toHaveFocus()
  expect(ref.current).toBe(screen.getByRole('button').element())
})

function ControlledPagination() {
  const [page, setPage] = React.useState(2)
  const [pageSize, setPageSize] = React.useState(25)

  return (
    <Pagination page={page} totalPages={200} aria-label="Pagination" onPageChange={setPage}>
      <PaginationContent>
        <PaginationNavigation>
          <PaginationPrevious />
          <PaginationPageJump />
          <PaginationNext />
        </PaginationNavigation>
        <PaginationPageList />
        <PaginationPageSize value={pageSize} options={[10, 25, 50]} onValueChange={setPageSize} />
      </PaginationContent>
    </Pagination>
  )
}

it('updates controlled page and page-size state through composed Pagination parts', async () => {
  const screen = await render(<ControlledPagination />)

  await expect
    .element(screen.getByRole('button', { name: '2/200: Edit page number' }))
    .toBeVisible()

  await userEvent.click(screen.getByRole('button', { name: 'Next page' }))
  await expect
    .element(screen.getByRole('button', { name: '3/200: Edit page number' }))
    .toBeVisible()

  await userEvent.click(screen.getByRole('radio', { name: '50' }))
  await expect
    .element(screen.getByRole('radio', { name: '50' }))
    .toHaveAttribute('aria-checked', 'true')
})

describe('accessibility', () => {
  it('has no axe violations across start, middle, end ranges and skeleton in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="flex w-236 max-w-full flex-col gap-4">
        <Pagination
          page={2}
          totalPages={200}
          aria-label="Pagination near the start"
          onPageChange={() => {}}
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
            <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={() => {}} />
          </PaginationContent>
        </Pagination>
        <Pagination
          page={100}
          totalPages={200}
          aria-label="Pagination in the middle"
          onPageChange={() => {}}
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
          </PaginationContent>
        </Pagination>
        <Pagination
          page={199}
          totalPages={200}
          aria-label="Pagination near the end"
          onPageChange={() => {}}
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
          </PaginationContent>
        </Pagination>
        <PaginationSkeleton />
      </div>
    ))
  })
})
