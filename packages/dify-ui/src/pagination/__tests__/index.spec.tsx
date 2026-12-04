import type { PaginationProps } from '../index'
import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../internal/a11y-test'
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

    await screen.getByRole('button', { name: 'Go to page 4' }).click()

    expect(onPageChange).toHaveBeenCalledWith(4)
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
