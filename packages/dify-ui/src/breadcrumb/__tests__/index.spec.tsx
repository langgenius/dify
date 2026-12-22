import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { IconButton } from '../../icon-button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '../../menu'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '../index'

function CustomLink({ children, ...props }: React.ComponentProps<'a'>) {
  return <a {...props}>{children}</a>
}

function RenderLinkExample() {
  const ref = React.useRef<HTMLAnchorElement>(null)
  return (
    <div className="flex flex-col gap-4">
      <Breadcrumb aria-label="Project path">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink ref={ref} render={<CustomLink href="#projects" />}>
              Projects
            </BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>Design system</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>
      <button type="button" onClick={() => ref.current?.focus()}>
        Focus project link
      </button>
    </div>
  )
}

describe('Breadcrumb', () => {
  it('exposes navigation landmark, excludes decorative separators from listitems, and supports keyboard focus', async () => {
    const screen = await render(
      <Breadcrumb aria-label="Breadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink href="#home">Home</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbLink href="#knowledge">Knowledge</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>Product documents</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>,
    )

    const navigation = screen.getByRole('navigation', { name: 'Breadcrumb' })
    await expect.element(navigation).toBeVisible()
    expect(navigation.getByRole('listitem').all()).toHaveLength(3)

    const home = navigation.getByRole('link', { name: 'Home' })
    ;(home.element() as HTMLElement).focus()
    await userEvent.tab()
    await expect.element(navigation.getByRole('link', { name: 'Knowledge' })).toHaveFocus()
    await expect
      .element(navigation.getByText('Product documents'))
      .toHaveAttribute('aria-current', 'page')
  })

  it('keeps current page links focusable and interactive', async () => {
    const screen = await render(
      <Breadcrumb aria-label="Breadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink href="#home">Home</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbLink href="#documents" aria-current="page">
              Documents
            </BreadcrumbLink>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>,
    )

    ;(screen.getByRole('link', { name: 'Home' }).element() as HTMLElement).focus()
    await userEvent.tab()
    const current = screen.getByRole('link', { name: 'Documents' })
    await expect.element(current).toHaveFocus()
    await expect.element(current).toHaveAttribute('aria-current', 'page')
    await expect.element(current).toHaveAttribute('href', '#documents')
    await expect.element(current).not.toHaveAttribute('aria-disabled')
  })

  it('forwards props and refs when composing BreadcrumbLink with render', async () => {
    const screen = await render(<RenderLinkExample />)

    await userEvent.click(screen.getByRole('button', { name: 'Focus project link' }))
    const projects = screen.getByRole('link', { name: 'Projects' })
    await expect.element(projects).toHaveFocus()
    await expect.element(projects).toHaveAttribute('href', '#projects')
  })

  it('composes with Menu for collapsed ancestors and restores focus on Escape', async () => {
    const screen = await render(
      <Breadcrumb aria-label="Breadcrumb">
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbLink href="#home">Home</BreadcrumbLink>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <Menu>
              <MenuTrigger
                render={
                  <IconButton aria-label="Show ancestor pages">
                    <span aria-hidden className="i-ri-more-line size-4" />
                  </IconButton>
                }
              />
              <MenuContent>
                <MenuItem render={<a href="#projects" />}>Projects</MenuItem>
                <MenuItem render={<a href="#knowledge" />}>Knowledge</MenuItem>
              </MenuContent>
            </Menu>
          </BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem>
            <BreadcrumbPage>Documents</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>,
    )

    const trigger = screen.getByRole('button', { name: 'Show ancestor pages' })
    ;(trigger.element() as HTMLElement).focus()
    await userEvent.keyboard('{Enter}')
    await expect.element(page.getByRole('menuitem', { name: 'Projects' })).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect.element(trigger).toHaveFocus()
  })

  describe('accessibility', () => {
    it('has no axe violations across default, labelledby, current link, and RTL variants in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex flex-col gap-4">
          <Breadcrumb aria-label="Breadcrumb">
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink href="#home">Home</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbLink href="#knowledge">Knowledge</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>Product documents</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>

          <div>
            <h2 id="breadcrumb-a11y-heading" className="system-md-medium text-text-primary">
              Project location
            </h2>
            <Breadcrumb aria-labelledby="breadcrumb-a11y-heading">
              <BreadcrumbList>
                <BreadcrumbItem>
                  <BreadcrumbLink href="#projects">Projects</BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator />
                <BreadcrumbItem>
                  <BreadcrumbLink href="#docs" aria-current="page">
                    Documents
                  </BreadcrumbLink>
                </BreadcrumbItem>
              </BreadcrumbList>
            </Breadcrumb>
          </div>

          <Breadcrumb dir="rtl" aria-label="مسار التنقل" lang="ar">
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink href="#home">الرئيسية</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>المستندات</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>
        </div>
      ))
    })
  })
})
