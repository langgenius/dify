import { Dialog, DialogPopup, DialogPortal, DialogTitle } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { gotoAnythingDialogHandle } from '@/app/components/goto-anything/handles'
import { render } from '@/test/render-with-router'
import { DetailSidebarTop } from '../top'

function TestGotoAnythingDialog() {
  return (
    <Dialog handle={gotoAnythingDialogHandle}>
      <DialogPortal>
        <DialogPopup>
          <DialogTitle>Goto Anything</DialogTitle>
        </DialogPopup>
      </DialogPortal>
    </Dialog>
  )
}

function TopOwner({ returnLabel = 'Studio' }: { returnLabel?: string }) {
  const [expanded, setExpanded] = useState(true)
  return (
    <div className="w-60">
      <DetailSidebarTop
        expand={expanded}
        onToggle={() => setExpanded((value) => !value)}
        returnHref="/apps"
        returnLabel={returnLabel}
      />
    </div>
  )
}

describe('DetailSidebarTop', () => {
  beforeEach(() => {
    gotoAnythingDialogHandle.close()
  })

  it('returns to the owning list as its only link', async () => {
    const screen = await render(<TopOwner />)
    await expect
      .element(screen.getByRole('link', { name: 'Studio' }))
      .toHaveAttribute('href', '/apps')
    expect(screen.getByRole('link').all()).toHaveLength(1)
  })

  it('keeps the sidebar controls reachable when the list name is too long to fit', async () => {
    const screen = await render(<TopOwner returnLabel={'Knowledge '.repeat(8)} />)
    const collapse = screen.getByRole('button', { name: 'layout.sidebar.collapseSidebar' })
    await expect.element(collapse).toBeVisible()
    expect(collapse.element().getBoundingClientRect().right).toBeLessThanOrEqual(
      screen.container.firstElementChild!.getBoundingClientRect().right,
    )
    const link = screen.getByRole('link').element()
    expect(link.scrollHeight).toBeLessThanOrEqual(link.clientHeight)
  })

  it('opens quick search and restores focus on Escape', async () => {
    const screen = await render(
      <>
        <TopOwner />
        <TestGotoAnythingDialog />
      </>,
    )
    const search = screen.getByRole('button', { name: 'app.gotoAnything.searchTitle' })

    await userEvent.click(search)
    await expect.element(screen.getByRole('dialog', { name: 'Goto Anything' })).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect
      .element(screen.getByRole('dialog', { name: 'Goto Anything' }))
      .not.toBeInTheDocument()
    await expect.element(search).toHaveFocus()
  })

  it('collapses and expands without dropping keyboard focus', async () => {
    const screen = await render(<TopOwner />)
    const collapse = screen.getByRole('button', { name: 'layout.sidebar.collapseSidebar' })
    await expect.element(collapse).toBeVisible()
    collapse.element().focus()

    await userEvent.keyboard('{Enter}')
    const expand = screen.getByRole('button', { name: 'layout.sidebar.expandSidebar' })
    await expect.element(expand).toHaveFocus()
    await expect.element(screen.getByRole('link', { name: 'Studio' })).not.toBeInTheDocument()

    await userEvent.keyboard('{Enter}')
    await expect.element(screen.getByRole('link', { name: 'Studio' })).toBeVisible()
    await expect.element(collapse).toHaveFocus()
  })
})
