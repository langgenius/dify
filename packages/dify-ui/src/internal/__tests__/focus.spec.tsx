import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Button } from '../../button'
import { Checkbox } from '../../checkbox'
import { FileTree, FileTreeFile } from '../../file-tree'
import { Input } from '../../input'
import { InputGroup, InputGroupInput } from '../../input-group'
import {
  Menu,
  MenuContent,
  MenuFilterProvider,
  MenuInput,
  MenuInputGroup,
  MenuItem,
  MenuTrigger,
} from '../../menu'
import { Slider, SliderControl, SliderIndicator, SliderThumb, SliderTrack } from '../../slider'
import { Switch } from '../../switch'
import { Tabs, TabsList, TabsPanel, TabsTab } from '../../tabs'

function getAccentColor() {
  const probe = document.createElement('div')
  probe.style.color = 'var(--color-state-accent-solid)'
  document.body.append(probe)
  const resolved = getComputedStyle(probe).color
  probe.remove()
  return resolved
}

describe('focus indicator outline contract', () => {
  it('paints a 2px solid outer accent outline on focus-visible controls and supports inset and suppression overrides', async () => {
    const screen = await render(
      <div className="flex gap-4 p-4">
        <Button variant="secondary">Outer</Button>
        <Button variant="secondary" className="outline-hidden">
          WithRestOutlineHidden
        </Button>
        <Button variant="secondary" className="focus-visible:-outline-offset-2">
          InsetOverride
        </Button>
        <Button variant="secondary" className="focus-visible:outline-none">
          Suppressed
        </Button>
      </div>,
    )

    const accent = getAccentColor()

    await userEvent.tab()
    const outer = screen.getByRole('button', { name: 'Outer' }).element()
    expect(outer.matches(':focus-visible')).toBe(true)
    const outerStyle = getComputedStyle(outer)
    expect(outerStyle.outlineStyle).toBe('solid')
    expect(outerStyle.outlineWidth).toBe('2px')
    expect(outerStyle.outlineOffset).toBe('0px')
    expect(outerStyle.outlineColor).toBe(accent)

    await userEvent.tab()
    const withHidden = screen.getByRole('button', { name: 'WithRestOutlineHidden' }).element()
    expect(withHidden.matches(':focus-visible')).toBe(true)
    const hiddenStyle = getComputedStyle(withHidden)
    expect(hiddenStyle.outlineStyle).toBe('solid')
    expect(hiddenStyle.outlineWidth).toBe('2px')
    expect(hiddenStyle.outlineOffset).toBe('0px')
    expect(hiddenStyle.outlineColor).toBe(accent)

    await userEvent.tab()
    const inset = screen.getByRole('button', { name: 'InsetOverride' }).element()
    expect(inset.matches(':focus-visible')).toBe(true)
    const insetStyle = getComputedStyle(inset)
    expect(insetStyle.outlineStyle).toBe('solid')
    expect(insetStyle.outlineWidth).toBe('2px')
    expect(insetStyle.outlineOffset).toBe('-2px')

    await userEvent.tab()
    const suppressed = screen.getByRole('button', { name: 'Suppressed' }).element()
    expect(suppressed.matches(':focus-visible')).toBe(true)
    expect(getComputedStyle(suppressed).outlineStyle).toBe('none')
  })

  it('keeps the primary button inner separator alongside the outer accent outline', async () => {
    const screen = await render(
      <div className="p-4">
        <Button variant="primary">Primary</Button>
      </div>,
    )

    const accent = getAccentColor()
    await userEvent.tab()

    const primary = screen.getByRole('button', { name: 'Primary' }).element()
    const style = getComputedStyle(primary)
    expect(style.outlineStyle).toBe('solid')
    expect(style.outlineWidth).toBe('2px')
    expect(style.outlineOffset).toBe('0px')
    expect(style.outlineColor).toBe(accent)
    expect(style.boxShadow).toContain('inset')
  })

  it('paints inset (-2px) and separated (+2px) outlines on inset and checked controls', async () => {
    const screen = await render(
      <div className="flex flex-col gap-4 p-4">
        <FileTree>
          <FileTreeFile>index.ts</FileTreeFile>
        </FileTree>
        <Checkbox aria-label="Agree" />
        <Switch aria-label="Enable" />
        <Tabs defaultValue="a">
          <TabsList>
            <TabsTab value="a">Tab A</TabsTab>
          </TabsList>
          <TabsPanel value="a" tabIndex={0}>
            Panel A
          </TabsPanel>
        </Tabs>
      </div>,
    )

    const accent = getAccentColor()

    await userEvent.tab()
    const fileRow = screen.getByRole('button', { name: 'index.ts' }).element()
    expect(getComputedStyle(fileRow).outlineStyle).toBe('solid')
    expect(getComputedStyle(fileRow).outlineWidth).toBe('2px')
    expect(getComputedStyle(fileRow).outlineOffset).toBe('-2px')
    expect(getComputedStyle(fileRow).outlineColor).toBe(accent)

    await userEvent.tab()
    const checkbox = screen.getByRole('checkbox', { name: 'Agree' }).element()
    expect(getComputedStyle(checkbox).outlineStyle).toBe('solid')
    expect(getComputedStyle(checkbox).outlineWidth).toBe('2px')
    expect(getComputedStyle(checkbox).outlineOffset).toBe('2px')

    await userEvent.tab()
    const switchEl = screen.getByRole('switch', { name: 'Enable' }).element()
    expect(getComputedStyle(switchEl).outlineStyle).toBe('solid')
    expect(getComputedStyle(switchEl).outlineWidth).toBe('2px')
    expect(getComputedStyle(switchEl).outlineOffset).toBe('2px')

    await userEvent.tab()
    const tab = screen.getByRole('tab', { name: 'Tab A' }).element()
    expect(getComputedStyle(tab).outlineStyle).toBe('solid')
    expect(getComputedStyle(tab).outlineOffset).toBe('0px')

    await userEvent.tab()
    const panel = screen.getByRole('tabpanel').element()
    expect(getComputedStyle(panel).outlineStyle).toBe('solid')
    expect(getComputedStyle(panel).outlineOffset).toBe('-2px')
  })

  it('paints focus outlines on Input, InputGroup, SliderThumb, and suppresses MenuInputGroup when highlight moves to items', async () => {
    const screen = await render(
      <div className="flex flex-col gap-4 p-4">
        <Input aria-label="Plain input" />
        <Input aria-label="Inset input" className="-outline-offset-2" />
        <InputGroup data-testid="group">
          <InputGroupInput aria-label="Grouped input" />
        </InputGroup>
        <Slider defaultValue={50}>
          <SliderControl>
            <SliderTrack>
              <SliderIndicator />
              <SliderThumb data-testid="thumb" />
            </SliderTrack>
          </SliderControl>
        </Slider>
      </div>,
    )

    const accent = getAccentColor()

    const plainInput = screen.getByRole('textbox', { name: 'Plain input' }).element()
    await userEvent.click(plainInput)
    expect(getComputedStyle(plainInput).outlineStyle).toBe('solid')
    expect(getComputedStyle(plainInput).outlineWidth).toBe('2px')
    expect(getComputedStyle(plainInput).outlineOffset).toBe('0px')
    expect(getComputedStyle(plainInput).outlineColor).toBe(accent)

    const insetInput = screen.getByRole('textbox', { name: 'Inset input' }).element()
    await userEvent.click(insetInput)
    expect(getComputedStyle(insetInput).outlineStyle).toBe('solid')
    expect(getComputedStyle(insetInput).outlineOffset).toBe('-2px')

    const groupedInput = screen.getByRole('textbox', { name: 'Grouped input' }).element()
    const group = screen.getByTestId('group').element()
    await userEvent.click(groupedInput)
    expect(getComputedStyle(group).outlineStyle).toBe('solid')
    expect(getComputedStyle(group).outlineWidth).toBe('2px')
    expect(getComputedStyle(group).outlineOffset).toBe('0px')

    await userEvent.tab()
    const thumb = screen.getByTestId('thumb').element()
    expect(getComputedStyle(thumb).outlineStyle).toBe('solid')
    expect(getComputedStyle(thumb).outlineWidth).toBe('2px')
    expect(getComputedStyle(thumb).outlineOffset).toBe('0px')
  })

  it('hides MenuInputGroup outline once keyboard highlight moves to a menu item', async () => {
    const screen = await render(
      <div className="p-4">
        <MenuFilterProvider>
          <Menu open>
            <MenuTrigger>Open menu</MenuTrigger>
            <MenuContent>
              <MenuInputGroup data-testid="menu-group">
                <MenuInput aria-label="Filter items" />
              </MenuInputGroup>
              <MenuItem>Alpha</MenuItem>
              <MenuItem>Beta</MenuItem>
            </MenuContent>
          </Menu>
        </MenuFilterProvider>
      </div>,
    )

    const filterInput = screen.getByRole('searchbox', { name: 'Filter items' }).element()
    const menuGroup = screen.getByTestId('menu-group').element()
    await userEvent.click(filterInput)

    await expect.poll(() => getComputedStyle(menuGroup).outlineStyle).toBe('solid')

    await userEvent.keyboard('{ArrowDown}')
    await expect.poll(() => getComputedStyle(menuGroup).outlineStyle).toBe('none')
  })
})
