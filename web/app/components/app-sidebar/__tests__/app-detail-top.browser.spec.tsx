import { Dialog, DialogPopup, DialogPortal, DialogTitle } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { useRememberStudioListHref } from '@/app/components/apps/list-navigation-state'
import { gotoAnythingDialogHandle } from '@/app/components/goto-anything/handles'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createTestQueryClient } from '@/test/query-client'
import { AppDetailTop } from '../app-detail-top'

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

function AppSidebarTopOwner() {
  const [expanded, setExpanded] = useState(true)
  return <AppDetailTop expand={expanded} onToggle={() => setExpanded((value) => !value)} />
}

function RememberedStudioTop() {
  useRememberStudioListHref('/apps', '/apps?tag=agent')
  return <AppDetailTop />
}

async function renderTop(ui: React.ReactNode) {
  const queryClient = createTestQueryClient()
  seedCurrentWorkspaceQuery(queryClient, { id: 'workspace-1' })
  return render(<QueryClientTestProvider queryClient={queryClient}>{ui}</QueryClientTestProvider>)
}

describe('AppDetailTop', () => {
  beforeEach(() => {
    gotoAnythingDialogHandle.close()
  })

  it('shows the Studio return link alongside quick search and restores focus on Escape', async () => {
    const screen = await renderTop(
      <>
        <RememberedStudioTop />
        <TestGotoAnythingDialog />
      </>,
    )
    const home = screen.getByRole('link', { name: 'navigation.mainNav.home' })
    const studio = screen.getByRole('link', { name: 'navigation.menus.apps' })
    const search = screen.getByRole('button', { name: 'app.gotoAnything.searchTitle' })
    await expect.element(home).not.toBeInTheDocument()
    await expect.element(studio).toHaveAttribute('href', '/apps?tag=agent')

    await userEvent.click(search)
    await expect.element(screen.getByRole('dialog', { name: 'Goto Anything' })).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect
      .element(screen.getByRole('dialog', { name: 'Goto Anything' }))
      .not.toBeInTheDocument()
    await expect.element(search).toHaveFocus()
  })

  it('collapses and expands without dropping keyboard focus', async () => {
    const screen = await renderTop(<AppSidebarTopOwner />)
    const collapse = screen.getByRole('button', { name: 'layout.sidebar.collapseSidebar' })
    await expect.element(collapse).toBeVisible()
    collapse.element().focus()

    await userEvent.keyboard('{Enter}')
    const expand = screen.getByRole('button', { name: 'layout.sidebar.expandSidebar' })
    await expect.element(expand).toHaveFocus()
    await expect
      .element(screen.getByRole('link', { name: 'navigation.menus.apps' }))
      .not.toBeInTheDocument()

    await userEvent.keyboard('{Enter}')
    await expect.element(screen.getByRole('link', { name: 'navigation.menus.apps' })).toBeVisible()
    await expect.element(collapse).toHaveFocus()
  })
})
