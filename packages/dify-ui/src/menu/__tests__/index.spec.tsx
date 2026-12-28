import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { DirectionProvider } from '../../direction-provider'
import { Input } from '../../input'
import {
  createMenuHandle,
  Menu,
  MenuCheckboxItem,
  MenuCheckboxItemIndicator,
  MenuClear,
  MenuContent,
  MenuEmpty,
  MenuFilterProvider,
  MenuGroup,
  MenuGroupLabel,
  MenuInput,
  MenuInputGroup,
  MenuItem,
  MenuLinkItem,
  MenuList,
  MenuPopup,
  MenuPortal,
  MenuPositioner,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuSeparator,
  MenuSubmenu,
  MenuSubmenuTrigger,
  MenuTrigger,
} from '../index'

const renderWithSafeViewport = (ui: React.ReactNode) =>
  render(<div style={{ minHeight: '100vh', minWidth: '100vw', padding: '240px' }}>{ui}</div>)

function FilterableMenu({ items = ['Rename workspace', 'Manage billing'] }: { items?: string[] }) {
  return (
    <MenuFilterProvider>
      <Menu open>
        <MenuTrigger>Workspace actions</MenuTrigger>
        <MenuContent>
          <MenuInputGroup>
            <span aria-hidden="true" data-testid="search-icon">
              🔍
            </span>
            <MenuInput aria-label="Filter actions" />
            <MenuClear data-testid="clear" />
          </MenuInputGroup>
          <MenuEmpty>No actions match</MenuEmpty>
          <MenuList>
            {items.map((item) => (
              <MenuItem key={item}>{item}</MenuItem>
            ))}
          </MenuList>
        </MenuContent>
      </Menu>
    </MenuFilterProvider>
  )
}

function GroupedFilterableMenu({ groups }: { groups: { label: string; items: string[] }[] }) {
  return (
    <MenuFilterProvider>
      <Menu open>
        <MenuTrigger>Workspace actions</MenuTrigger>
        <MenuContent>
          <MenuInputGroup>
            <MenuInput aria-label="Filter actions" />
          </MenuInputGroup>
          <MenuEmpty>No actions match</MenuEmpty>
          <MenuList>
            {groups.map((group) => (
              <MenuGroup key={group.label}>
                <MenuGroupLabel>{group.label}</MenuGroupLabel>
                {group.items.map((item) => (
                  <MenuItem key={item}>{item}</MenuItem>
                ))}
              </MenuGroup>
            ))}
          </MenuList>
        </MenuContent>
      </Menu>
    </MenuFilterProvider>
  )
}

describe('menu wrapper', () => {
  describe('filtering', () => {
    it('should size the filter input group like a medium Input', async () => {
      const screen = await renderWithSafeViewport(
        <div>
          <Input aria-label="Reference" />
          <FilterableMenu />
        </div>,
      )
      const reference = screen.getByRole('textbox', { name: 'Reference' }).element()
      const input = screen.getByRole('searchbox', { name: 'Filter actions' }).element()

      expect(input.parentElement!.getBoundingClientRect().height).toBe(
        reference.getBoundingClientRect().height,
      )
      expect(getComputedStyle(input).fontSize).toBe(getComputedStyle(reference).fontSize)
    })

    it('should focus the filter input when the input group surface is pressed', async () => {
      const screen = await renderWithSafeViewport(<FilterableMenu />)
      const input = screen.getByRole('searchbox', { name: 'Filter actions' })

      await expect.element(input).toHaveFocus()
      ;(input.element() as HTMLInputElement).blur()
      await expect.element(input).not.toHaveFocus()

      await userEvent.click(screen.getByTestId('search-icon'))

      await expect.element(input).toHaveFocus()
    })

    it('should draw the input ring from the highlighted state instead of focus', async () => {
      const screen = await renderWithSafeViewport(<FilterableMenu />)
      const input = screen.getByRole('searchbox', { name: 'Filter actions' })
      const hasOutline = () => {
        const style = getComputedStyle(input.element().parentElement!)
        return style.outlineStyle === 'solid' && style.outlineWidth === '2px'
      }

      await expect.element(input).toHaveFocus()
      // Base UI owns when the input is highlighted; this checks what the group draws for each state.
      input.element().removeAttribute('data-highlighted')
      await expect.poll(hasOutline).toBe(false)

      input.element().setAttribute('data-highlighted', '')
      await expect.poll(hasOutline).toBe(true)
    })

    it('should drop the list padding once filtering leaves no item', async () => {
      const screen = await renderWithSafeViewport(<FilterableMenu />)
      const list = screen.getByRole('menu').element()

      expect(getComputedStyle(list).paddingTop).toBe('4px')
      await userEvent.fill(screen.getByRole('searchbox', { name: 'Filter actions' }), 'zzz')
      await expect.element(screen.getByText('No actions match')).toBeVisible()
      expect(getComputedStyle(list).paddingTop).toBe('0px')
      expect(getComputedStyle(list).paddingBottom).toBe('0px')
    })

    it('should drop the list padding once filtering hides every group', async () => {
      const screen = await renderWithSafeViewport(
        <GroupedFilterableMenu groups={[{ label: 'Workspace', items: ['Rename', 'Billing'] }]} />,
      )
      const list = screen.getByRole('menu').element()

      expect(getComputedStyle(list).paddingTop).toBe('4px')
      await userEvent.fill(screen.getByRole('searchbox', { name: 'Filter actions' }), 'zzz')
      await expect.element(screen.getByText('No actions match')).toBeVisible()
      expect(list.querySelector('[role=group][hidden]')).not.toBeNull()
      expect(getComputedStyle(list).paddingTop).toBe('0px')
    })

    it('should drop the list padding while its only group has no items', async () => {
      const screen = await renderWithSafeViewport(
        <GroupedFilterableMenu groups={[{ label: 'Metrics', items: [] }]} />,
      )
      const list = screen.getByRole('menu').element()

      expect(list.querySelector('[role=group]:not([hidden])')).not.toBeNull()
      expect(getComputedStyle(list).paddingTop).toBe('0px')
    })

    it('should keep the input in view when the available height is smaller than the list', async () => {
      const originalViewport = { height: window.innerHeight, width: window.innerWidth }
      await page.viewport(800, 260)

      try {
        const screen = await render(
          <FilterableMenu
            items={Array.from({ length: 30 }, (_, index) => `Action ${index + 1}`)}
          />,
        )
        const popup = screen.getByRole('dialog')
        const list = screen.getByRole('menu')
        const input = screen.getByRole('searchbox', { name: 'Filter actions' })

        await expect.element(input).toHaveFocus()
        await userEvent.keyboard('{ArrowDown}'.repeat(30))
        await expect
          .element(screen.getByRole('menuitem', { name: 'Action 30' }))
          .toHaveAttribute('data-highlighted')

        await expect
          .poll(() => popup.element().scrollHeight <= popup.element().clientHeight)
          .toBe(true)
        await expect
          .poll(() => list.element().scrollHeight > list.element().clientHeight)
          .toBe(true)
        await expect
          .poll(() => {
            const popupRect = popup.element().getBoundingClientRect()
            const inputRect = input.element().getBoundingClientRect()
            return inputRect.top >= popupRect.top && inputRect.bottom <= popupRect.bottom
          })
          .toBe(true)
      } finally {
        await page.viewport(originalViewport.width, originalViewport.height)
      }
    })

    it('should reset the query from the clear control and keep focus in the input', async () => {
      const screen = await renderWithSafeViewport(<FilterableMenu />)
      const input = screen.getByRole('searchbox', { name: 'Filter actions' })

      await userEvent.fill(input, 'bill')
      await expect.element(screen.getByRole('menuitem', { name: 'Manage billing' })).toBeVisible()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Rename workspace' }))
        .not.toBeInTheDocument()

      await userEvent.click(screen.getByTestId('clear'))

      await expect.element(input).toHaveValue('')
      await expect.element(input).toHaveFocus()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Rename workspace' }))
        .toBeInTheDocument()
    })

    it('should filter groups, hide unmatched separators, coordinate submenus, announce empty state, and close on Shift+Tab', async () => {
      const actionGroups = [
        {
          label: 'Workspace',
          actions: ['Rename workspace', 'Invite members', 'Manage billing'],
        },
        {
          label: 'Danger zone',
          actions: ['Archive workspace', 'Delete workspace'],
        },
      ]
      const moveTargets = ['Personal space', 'Team space', 'Archive']
      const shareTargets = ['Design team', 'Engineering team', 'Everyone']

      function FilterableDemo() {
        const [lastAction, setLastAction] = React.useState<string | null>(null)

        return (
          <div>
            <MenuFilterProvider>
              <Menu>
                <MenuTrigger>Workspace actions</MenuTrigger>
                <MenuContent className="w-64">
                  <MenuInputGroup>
                    <MenuInput aria-label="Filter actions" placeholder="Filter actions…" />
                    <MenuClear />
                  </MenuInputGroup>
                  <MenuEmpty>No actions match</MenuEmpty>
                  <MenuList>
                    {actionGroups.map((group, index) => (
                      <MenuGroup key={group.label}>
                        {index > 0 && <MenuSeparator data-testid="group-separator" />}
                        <MenuGroupLabel>{group.label}</MenuGroupLabel>
                        {group.actions.map((action) => (
                          <MenuItem
                            key={action}
                            variant={group.label === 'Danger zone' ? 'destructive' : 'default'}
                            onClick={() => setLastAction(action)}
                          >
                            {action}
                          </MenuItem>
                        ))}
                        {index === 0 && (
                          <React.Fragment>
                            <MenuSubmenu>
                              <MenuSubmenuTrigger>Move to</MenuSubmenuTrigger>
                              <MenuContent>
                                <MenuList>
                                  {moveTargets.map((target) => (
                                    <MenuItem
                                      key={target}
                                      onClick={() => setLastAction(`Move to ${target}`)}
                                    >
                                      {target}
                                    </MenuItem>
                                  ))}
                                </MenuList>
                              </MenuContent>
                            </MenuSubmenu>
                            <MenuFilterProvider>
                              <MenuSubmenu>
                                <MenuSubmenuTrigger>Share with</MenuSubmenuTrigger>
                                <MenuContent>
                                  <MenuInputGroup>
                                    <MenuInput
                                      aria-label="Filter teams"
                                      placeholder="Filter teams…"
                                    />
                                    <MenuClear />
                                  </MenuInputGroup>
                                  <MenuEmpty>No teams match</MenuEmpty>
                                  <MenuList>
                                    {shareTargets.map((target) => (
                                      <MenuItem
                                        key={target}
                                        onClick={() => setLastAction(`Share with ${target}`)}
                                      >
                                        {target}
                                      </MenuItem>
                                    ))}
                                  </MenuList>
                                </MenuContent>
                              </MenuSubmenu>
                            </MenuFilterProvider>
                          </React.Fragment>
                        )}
                      </MenuGroup>
                    ))}
                  </MenuList>
                </MenuContent>
              </Menu>
            </MenuFilterProvider>
            <p role="status" aria-label="Last action">
              {lastAction ?? 'No action yet'}
            </p>
          </div>
        )
      }

      const screen = await renderWithSafeViewport(<FilterableDemo />)
      const trigger = screen.getByRole('button', { name: 'Workspace actions' })

      await trigger.click()
      const input = screen.getByRole('searchbox', { name: 'Filter actions' })
      await expect.element(input).toHaveFocus()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Manage billing' }))
        .toBeInTheDocument()
      const groupSeparator = screen.getByTestId('group-separator')
      await expect.element(groupSeparator).toBeVisible()

      await userEvent.type(input, 'billing')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Manage billing' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Rename workspace' }))
        .not.toBeInTheDocument()
      await expect.element(screen.getByText('Danger zone')).not.toBeVisible()

      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Manage billing' }))
        .toHaveAttribute('data-highlighted')
      await expect.element(input).toHaveFocus()
      await expect.element(input).not.toHaveAttribute('data-highlighted')

      await userEvent.clear(input)
      await userEvent.type(input, 'archive')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Archive workspace' }))
        .toBeInTheDocument()
      await expect.element(screen.getByText('Workspace')).not.toBeVisible()
      await expect.element(groupSeparator).not.toBeVisible()

      // Unfiltered submenu opens from parent query and closes back into it.
      await userEvent.clear(input)
      await userEvent.type(input, 'move')
      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Move to' }))
        .toHaveAttribute('data-highlighted')
      await userEvent.keyboard('{ArrowRight}')
      await expect.element(screen.getByRole('menuitem', { name: 'Personal space' })).toHaveFocus()
      await userEvent.keyboard('{ArrowLeft}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Team space' }))
        .not.toBeInTheDocument()

      // Filterable submenu focuses its own input and preserves parent query when closed.
      await userEvent.clear(input)
      await userEvent.type(input, 'share')
      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Share with' }))
        .toHaveAttribute('data-highlighted')
      await userEvent.keyboard('{ArrowRight}')
      const submenuInput = screen.getByRole('searchbox', { name: 'Filter teams' })
      await expect.element(submenuInput).toHaveFocus()
      await userEvent.keyboard('{ArrowLeft}')
      await expect.element(submenuInput).not.toBeInTheDocument()
      await expect.element(input).toHaveFocus()
      await expect.element(input).toHaveValue('share')

      await userEvent.keyboard('{ArrowRight}')
      const reopenedSubmenuInput = screen.getByRole('searchbox', { name: 'Filter teams' })
      await expect.element(reopenedSubmenuInput).toHaveFocus()
      await userEvent.type(reopenedSubmenuInput, 'eng')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Engineering team' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Everyone' }))
        .not.toBeInTheDocument()
      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Engineering team' }))
        .toHaveAttribute('data-highlighted')
      await userEvent.keyboard('{Enter}')
      await expect
        .element(screen.getByRole('status', { name: 'Last action' }))
        .toHaveTextContent('Share with Engineering team')
      await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
      await expect.element(input).not.toBeInTheDocument()

      // Empty state announces with role="status", and top-level Enter selects matched action.
      await trigger.click()
      const reopenedInput = screen.getByRole('searchbox', { name: 'Filter actions' })
      await expect.element(reopenedInput).toHaveFocus()
      await userEvent.type(reopenedInput, 'zzz')
      await expect.element(screen.getByText('No actions match')).toHaveAttribute('role', 'status')

      await userEvent.clear(reopenedInput)
      await userEvent.type(reopenedInput, 'rename')
      await userEvent.keyboard('{ArrowDown}')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Rename workspace' }))
        .toHaveAttribute('data-highlighted')
      await userEvent.keyboard('{Enter}')
      await expect
        .element(screen.getByRole('status', { name: 'Last action' }))
        .toHaveTextContent('Rename workspace')
      await expect.element(reopenedInput).not.toBeInTheDocument()

      // Shift+Tab closes the filterable menu and returns focus to the trigger.
      await trigger.click()
      const finalInput = screen.getByRole('searchbox', { name: 'Filter actions' })
      const popup = screen.getByRole('menu')
      await expect.element(finalInput).toHaveFocus()
      await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
      await expect.element(trigger).toHaveFocus()
      await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
      await expect.element(popup).not.toBeInTheDocument()
    })
  })

  describe('RTL and detached triggers', () => {
    it('should mirror submenu arrow and reverse horizontal submenu keys in RTL', async () => {
      const screen = await render(
        <DirectionProvider direction="rtl">
          <div
            lang="ar"
            dir="rtl"
            className="flex min-h-64 w-[min(36rem,calc(100vw-2rem))] items-start p-12"
          >
            <Menu>
              <MenuTrigger>الإجراءات</MenuTrigger>
              <MenuContent lang="ar" dir="rtl">
                <MenuSubmenu>
                  <MenuSubmenuTrigger>
                    <span>مشاركة</span>
                  </MenuSubmenuTrigger>
                  <MenuContent lang="ar" dir="rtl">
                    <MenuItem>البريد الإلكتروني</MenuItem>
                    <MenuItem>نسخ الرابط</MenuItem>
                  </MenuContent>
                </MenuSubmenu>
                <MenuItem>تنزيل</MenuItem>
              </MenuContent>
            </Menu>
          </div>
        </DirectionProvider>,
      )

      const trigger = screen.getByRole('button', { name: 'الإجراءات' })
      trigger.element().focus()
      await userEvent.keyboard('{ArrowDown}')

      const share = screen.getByRole('menuitem', { name: 'مشاركة' })
      await expect.element(share).toHaveFocus()

      const arrow = share.element().querySelector('[aria-hidden]')!
      expect(getComputedStyle(arrow).scale).toBe('-1 1')
      expect(arrow.getBoundingClientRect().right).toBeLessThanOrEqual(
        screen.getByText('مشاركة').element().getBoundingClientRect().left,
      )

      await userEvent.keyboard('{ArrowLeft}')
      const submenu = screen.getByRole('menu', { name: 'مشاركة' })
      await expect.element(screen.getByRole('menuitem', { name: 'البريد الإلكتروني' })).toHaveFocus()
      await expect
        .poll(() => submenu.element().getBoundingClientRect().right)
        .toBeLessThanOrEqual(share.element().getBoundingClientRect().left)

      await userEvent.keyboard('{ArrowRight}')
      await expect.element(share).toHaveFocus()
      await expect.element(screen.getByRole('menu', { name: 'مشاركة' })).not.toBeInTheDocument()

      await userEvent.keyboard('{Escape}')
      await expect.element(trigger).toHaveFocus()
      await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
    })

    it('should open a detached menu with payload via keyboard and restore focus on activation', async () => {
      function DetachedTriggerDemo() {
        const [handle] = React.useState(() => createMenuHandle<{ name: string }>())
        const [selected, setSelected] = React.useState('')
        return (
          <React.Fragment>
            <MenuTrigger handle={handle} payload={{ name: 'Report' }}>
              Report actions
            </MenuTrigger>
            <Menu handle={handle}>
              {({ payload }) => (
                <MenuContent>
                  <MenuGroup>
                    <MenuGroupLabel>{payload?.name}</MenuGroupLabel>
                    <MenuItem onClick={() => setSelected(payload?.name ?? '')}>Archive</MenuItem>
                  </MenuGroup>
                </MenuContent>
              )}
            </Menu>
            <output aria-label="Archived document">{selected}</output>
          </React.Fragment>
        )
      }

      const screen = await render(<DetachedTriggerDemo />)
      const trigger = screen.getByRole('button', { name: 'Report actions' })
      trigger.element().focus()
      await userEvent.keyboard('{ArrowDown}')

      const archive = screen.getByRole('menuitem', { name: 'Archive' })
      await expect.element(archive).toHaveFocus()
      await userEvent.keyboard('{Enter}')

      await expect
        .element(screen.getByRole('status', { name: 'Archived document' }))
        .toHaveTextContent('Report')
      await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
      await expect.element(trigger).toHaveFocus()
    })
  })

  describe('MenuContent', () => {
    it('should inherit bottom-center positioning when props are omitted', async () => {
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuItem>Content action</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await expect.element(screen.getByRole('menu')).toHaveAttribute('data-side', 'bottom')
      await expect.element(screen.getByRole('menu')).toHaveAttribute('data-align', 'center')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Content action' }))
        .toBeInTheDocument()
    })

    it('should apply custom placement when custom positioning props are provided', async () => {
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent side="top" align="start" sideOffset={12} alignOffset={-3}>
            <MenuItem>Custom content</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await expect.element(screen.getByRole('menu')).toHaveAttribute('data-side', 'top')
      await expect.element(screen.getByRole('menu')).toHaveAttribute('data-align', 'start')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Custom content' }))
        .toBeInTheDocument()
    })

    it('should forward popup attributes and handlers directly', async () => {
      const handlePopupClick = vi.fn()

      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent id="dropdown-content-popup" onClick={handlePopupClick}>
            <MenuItem>Passthrough content</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await screen.getByRole('menu').click()

      await expect.element(screen.getByRole('menu')).toHaveAttribute('id', 'dropdown-content-popup')
      expect(handlePopupClick).toHaveBeenCalledTimes(1)
    })

    it('should support explicit anatomy when the positioner needs custom props', async () => {
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuPortal>
            <MenuPositioner data-testid="custom-positioner" side="top" align="start">
              <MenuPopup>
                <MenuItem>Anatomy action</MenuItem>
              </MenuPopup>
            </MenuPositioner>
          </MenuPortal>
        </Menu>,
      )

      await expect
        .element(screen.getByTestId('custom-positioner'))
        .toHaveAttribute('data-side', 'top')
      await expect
        .element(screen.getByRole('menuitem', { name: 'Anatomy action' }))
        .toBeInTheDocument()
    })
  })

  describe('popup width', () => {
    const widthOf = (locator: { element: () => Element }) =>
      (locator.element() as HTMLElement).offsetWidth

    it.each([{ side: 'bottom' }, { side: 'top' }] as const)(
      'should be at least as wide as its trigger on the $side side',
      async ({ side }) => {
        const screen = await renderWithSafeViewport(
          <Menu open>
            <MenuTrigger style={{ width: 240 }}>Sort by</MenuTrigger>
            <MenuContent side={side}>
              <MenuItem>Name</MenuItem>
            </MenuContent>
          </Menu>,
        )

        await expect.element(screen.getByRole('menu')).toHaveAttribute('data-side', side)
        await expect.poll(() => widthOf(screen.getByRole('menu'))).toBe(240)
      },
    )

    it('should grow past a narrow trigger to fit its items', async () => {
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger style={{ width: 24 }} aria-label="More actions" />
          <MenuContent>
            <MenuItem>Duplicate this workflow</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await expect.poll(() => widthOf(screen.getByRole('menu'))).toBeGreaterThan(100)
    })

    it('should let a caller replace the minimum width', async () => {
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger style={{ width: 240 }}>Conversation title</MenuTrigger>
          <MenuContent className="min-w-40">
            <MenuItem>Pin</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await expect.poll(() => widthOf(screen.getByRole('menu'))).toBe(160)
    })

    it.each([{ side: 'inline-end' }, { side: 'bottom' }] as const)(
      'should not stretch a submenu to its trigger on the $side side',
      async ({ side }) => {
        await page.viewport(1024, 768)
        const screen = await renderWithSafeViewport(
          <Menu open>
            <MenuTrigger>Open</MenuTrigger>
            <MenuContent className="w-60">
              <MenuSubmenu open>
                <MenuSubmenuTrigger>Theme</MenuSubmenuTrigger>
                <MenuContent side={side}>
                  <MenuItem>Dark</MenuItem>
                </MenuContent>
              </MenuSubmenu>
            </MenuContent>
          </Menu>,
        )

        const submenu = screen.getByRole('menu', { name: 'Theme' })
        await expect.element(submenu).toHaveAttribute('data-side', side)
        await expect
          .poll(() => getComputedStyle(submenu.element()).getPropertyValue('--anchor-width'))
          .toMatch(/^2\d\d/)
        expect(widthOf(submenu)).toBeLessThan(120)
      },
    )

    it('should stay inside the viewport when the trigger is wider', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger style={{ width: '150vw' }}>Open</MenuTrigger>
          <MenuContent align="start">
            <MenuItem>Name</MenuItem>
          </MenuContent>
        </Menu>,
      )

      const menu = screen.getByRole('menu')
      await expect.poll(() => widthOf(menu)).toBeGreaterThan(window.innerWidth / 2)
      expect(widthOf(menu)).toBeLessThanOrEqual(window.innerWidth)
    })
  })

  describe('MenuContent inside a submenu', () => {
    it('should place sub-content inline-end-start when side and align are omitted', async () => {
      await page.viewport(1024, 768)
      const screen = await renderWithSafeViewport(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuSubmenu open>
              <MenuSubmenuTrigger>More actions</MenuSubmenuTrigger>
              <MenuContent>
                <MenuItem>Sub action</MenuItem>
              </MenuContent>
            </MenuSubmenu>
          </MenuContent>
        </Menu>,
      )

      const submenu = screen.getByRole('menu', { name: 'More actions' })
      const submenuTrigger = screen.getByRole('menuitem', { name: 'More actions' })

      await expect.element(submenu).toHaveAttribute('data-side', 'inline-end')
      await expect.element(submenu).toHaveAttribute('data-align', 'start')
      // Left-to-right, so the submenu sits to the right of its trigger.
      await expect
        .poll(
          () =>
            submenu.element().getBoundingClientRect().left >=
            submenuTrigger.element().getBoundingClientRect().right - 1,
        )
        .toBe(true)
      await expect.element(screen.getByRole('menuitem', { name: 'Sub action' })).toBeInTheDocument()
    })

    it('should apply custom placement and forward popup props for sub-content', async () => {
      const handlePopupClick = vi.fn()

      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuSubmenu open>
              <MenuSubmenuTrigger>More actions</MenuSubmenuTrigger>
              <MenuContent
                side="right"
                align="end"
                sideOffset={6}
                alignOffset={2}
                id="dropdown-sub-popup"
                onClick={handlePopupClick}
              >
                <MenuItem>Custom sub action</MenuItem>
              </MenuContent>
            </MenuSubmenu>
          </MenuContent>
        </Menu>,
      )

      await screen.getByRole('menu', { name: 'More actions' }).click()

      await expect
        .element(screen.getByRole('menu', { name: 'More actions' }))
        .toHaveAttribute('data-side', 'right')
      await expect
        .element(screen.getByRole('menu', { name: 'More actions' }))
        .toHaveAttribute('data-align', 'end')
      await expect
        .element(screen.getByRole('menu', { name: 'More actions' }))
        .toHaveAttribute('id', 'dropdown-sub-popup')
      expect(handlePopupClick).toHaveBeenCalledTimes(1)
    })
  })

  describe('MenuSubmenuTrigger', () => {
    it('should render submenu trigger content when trigger children are provided', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuSubmenu open>
              <MenuSubmenuTrigger>Trigger item</MenuSubmenuTrigger>
            </MenuSubmenu>
          </MenuContent>
        </Menu>,
      )

      await expect
        .element(screen.getByRole('menuitem', { name: 'Trigger item' }))
        .toBeInTheDocument()
    })

    it.each(['default', 'destructive'] as const)(
      'should remain interactive and set data-variant on submenu trigger when variant is %s',
      async (variant) => {
        const handleClick = vi.fn()

        const screen = await render(
          <Menu open>
            <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
            <MenuContent>
              <MenuSubmenu open>
                <MenuSubmenuTrigger
                  variant={variant}
                  aria-label="submenu action"
                  id={`submenu-trigger-${variant}`}
                  onClick={handleClick}
                >
                  Trigger item
                </MenuSubmenuTrigger>
              </MenuSubmenu>
            </MenuContent>
          </Menu>,
        )

        await screen.getByRole('menuitem', { name: 'submenu action' }).click()
        await expect
          .element(screen.getByRole('menuitem', { name: 'submenu action' }))
          .toHaveAttribute('id', `submenu-trigger-${variant}`)
        await expect
          .element(screen.getByRole('menuitem', { name: 'submenu action' }))
          .toHaveAttribute('data-variant', variant)
        expect(handleClick).toHaveBeenCalledTimes(1)
      },
    )
  })

  describe('MenuItem', () => {
    it.each(['default', 'destructive'] as const)(
      'should remain interactive and set data-variant when variant is %s',
      async (variant) => {
        const handleClick = vi.fn()

        const screen = await render(
          <Menu open>
            <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
            <MenuContent>
              <MenuItem
                variant={variant}
                aria-label="menu action"
                id={`menu-item-${variant}`}
                onClick={handleClick}
              >
                Item label
              </MenuItem>
            </MenuContent>
          </Menu>,
        )

        await screen.getByRole('menuitem', { name: 'menu action' }).click()
        await expect
          .element(screen.getByRole('menuitem', { name: 'menu action' }))
          .toHaveAttribute('id', `menu-item-${variant}`)
        await expect
          .element(screen.getByRole('menuitem', { name: 'menu action' }))
          .toHaveAttribute('data-variant', variant)
        expect(handleClick).toHaveBeenCalledTimes(1)
      },
    )
  })

  describe('MenuLinkItem', () => {
    it('should render as anchor and keep href/target attributes when link props are provided', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuLinkItem href="https://example.com/docs" target="_blank" rel="noopener noreferrer">
              Docs
            </MenuLinkItem>
          </MenuContent>
        </Menu>,
      )

      const link = screen.getByRole('menuitem', { name: 'Docs' }).element()
      expect(link.tagName.toLowerCase()).toBe('a')
      expect(link).toHaveAttribute('href', 'https://example.com/docs')
      expect(link).toHaveAttribute('target', '_blank')
      expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    })

    it('should keep link semantics and not leak closeOnClick prop when closeOnClick is false', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuLinkItem
              href="https://example.com/docs"
              closeOnClick={false}
              aria-label="docs link"
            >
              Docs
            </MenuLinkItem>
          </MenuContent>
        </Menu>,
      )

      const link = screen.getByRole('menuitem', { name: 'docs link' }).element()
      expect(link.tagName.toLowerCase()).toBe('a')
      expect(link).toHaveAttribute('href', 'https://example.com/docs')
      expect(link).not.toHaveAttribute('closeOnClick')
    })

    it('should preserve link semantics when render prop uses a custom anchor element', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuLinkItem render={<a href="/account" />} aria-label="account link">
              Account settings
            </MenuLinkItem>
          </MenuContent>
        </Menu>,
      )

      const link = screen.getByRole('menuitem', { name: 'account link' }).element()
      expect(link.tagName.toLowerCase()).toBe('a')
      expect(link).toHaveAttribute('href', '/account')
      expect(link).toHaveTextContent('Account settings')
    })

    it.each(['default', 'destructive'] as const)(
      'should remain interactive and set data-variant when variant is %s',
      async (variant) => {
        const handleClick = vi.fn()

        const screen = await render(
          <Menu open>
            <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
            <MenuContent>
              <MenuLinkItem
                variant={variant}
                href="https://example.com/docs"
                aria-label="docs link"
                id={`menu-link-${variant}`}
                onClick={(event) => {
                  event.preventDefault()
                  handleClick(event)
                }}
              >
                Docs
              </MenuLinkItem>
            </MenuContent>
          </Menu>,
        )

        await screen.getByRole('menuitem', { name: 'docs link' }).click()

        const link = screen.getByRole('menuitem', { name: 'docs link' }).element()
        expect(link.tagName.toLowerCase()).toBe('a')
        expect(link).toHaveAttribute('id', `menu-link-${variant}`)
        expect(link).toHaveAttribute('data-variant', variant)
        expect(handleClick).toHaveBeenCalledTimes(1)
      },
    )
  })

  describe('MenuSeparator', () => {
    it('should keep surrounding menu rows rendered when separator is placed between items', async () => {
      const screen = await render(
        <Menu open>
          <MenuTrigger aria-label="menu trigger">Open</MenuTrigger>
          <MenuContent>
            <MenuItem>First action</MenuItem>
            <MenuSeparator />
            <MenuItem>Second action</MenuItem>
          </MenuContent>
        </Menu>,
      )

      await expect
        .element(screen.getByRole('menuitem', { name: 'First action' }))
        .toBeInTheDocument()
      await expect
        .element(screen.getByRole('menuitem', { name: 'Second action' }))
        .toBeInTheDocument()
      expect(screen.getByRole('separator').elements()).toHaveLength(1)
    })
  })
})

it('resolves submenu popup classes with the popup state', async () => {
  const screen = await render(
    <Menu open>
      <MenuTrigger>Open audit menu</MenuTrigger>
      <MenuContent>
        <MenuSubmenu open>
          <MenuSubmenuTrigger>More audit actions</MenuSubmenuTrigger>
          <MenuContent className={(state) => (state.open ? 'opacity-50' : 'opacity-100')}>
            <MenuItem>Audit action</MenuItem>
          </MenuContent>
        </MenuSubmenu>
      </MenuContent>
    </Menu>,
  )

  await expect
    .element(screen.getByRole('menu', { name: 'More audit actions' }))
    .toHaveStyle({ opacity: '0.5' })
})

describe('accessibility', () => {
  it('should have no violations in light and dark themes when open', async () => {
    await expectA11yThemes({
      render: () => (
        <Menu defaultOpen>
          <MenuTrigger className="rounded-lg border border-divider-subtle bg-components-button-secondary-bg px-3 py-1.5 text-sm text-text-secondary">
            Actions
          </MenuTrigger>
          <MenuContent>
            <MenuGroup>
              <MenuGroupLabel>Edit</MenuGroupLabel>
              <MenuItem>Rename</MenuItem>
              <MenuItem disabled>Move to Workspace</MenuItem>
            </MenuGroup>
            <MenuSeparator />
            <MenuGroup>
              <MenuGroupLabel>Sort by</MenuGroupLabel>
              <MenuRadioGroup value="newest">
                <MenuRadioItem value="newest">
                  Newest first
                  <MenuRadioItemIndicator />
                </MenuRadioItem>
                <MenuRadioItem value="oldest">
                  Oldest first
                  <MenuRadioItemIndicator />
                </MenuRadioItem>
              </MenuRadioGroup>
            </MenuGroup>
            <MenuSeparator />
            <MenuCheckboxItem checked>
              Show Archived
              <MenuCheckboxItemIndicator />
            </MenuCheckboxItem>
            <MenuSeparator />
            <MenuLinkItem href="https://docs.dify.ai">Dify Docs</MenuLinkItem>
            <MenuSubmenu>
              <MenuSubmenuTrigger>Share</MenuSubmenuTrigger>
              <MenuContent>
                <MenuItem>Email</MenuItem>
              </MenuContent>
            </MenuSubmenu>
            <MenuSeparator />
            <MenuItem variant="destructive">Delete</MenuItem>
          </MenuContent>
        </Menu>
      ),
      play: async ({ screen }) => {
        await expect.element(screen.getByRole('menu')).toBeVisible()
      },
      rules: [
        {
          // Dark-mode `MenuGroupLabel` pairs `text-text-tertiary` (`#8a8d96`) with `bg-components-panel-bg-blur` (`#2c2c2f`, 4.19:1).
          id: 'color-contrast',
          selector: '*:not(html[data-theme="dark"] [role="group"] > .text-text-tertiary)',
        },
      ],
    })
  })

  it('should have no violations in light and dark themes for a filterable menu', async () => {
    await expectA11yThemes({
      render: () => (
        <MenuFilterProvider>
          <Menu defaultOpen>
            <MenuTrigger className="rounded-lg border border-divider-subtle bg-components-button-secondary-bg px-3 py-1.5 text-sm text-text-secondary">
              Workspace actions
            </MenuTrigger>
            <MenuContent className="w-64">
              <MenuInputGroup>
                <span
                  aria-hidden
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <MenuInput aria-label="Filter actions" placeholder="Filter actions…" />
                <MenuClear />
              </MenuInputGroup>
              <MenuEmpty>No actions match</MenuEmpty>
              <MenuList>
                <MenuGroup>
                  <MenuGroupLabel>Workspace</MenuGroupLabel>
                  <MenuItem>Rename workspace</MenuItem>
                  <MenuItem>Manage billing</MenuItem>
                </MenuGroup>
              </MenuList>
            </MenuContent>
          </Menu>
        </MenuFilterProvider>
      ),
      play: async ({ screen }) => {
        await expect
          .element(screen.getByRole('searchbox', { name: 'Filter actions' }))
          .toBeVisible()
      },
      rules: [
        {
          // Dark-mode `MenuGroupLabel` pairs `text-text-tertiary` (`#8a8d96`) with `bg-components-panel-bg-blur` (`#2c2c2f`, 4.19:1).
          id: 'color-contrast',
          selector: '*:not(html[data-theme="dark"] [role="group"] > .text-text-tertiary)',
        },
      ],
    })
  })
})
