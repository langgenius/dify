import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lint = (source: string[]) =>
  lintRule('no-overlay-delay-override', source.join('\n'), 'fixture.tsx')

it('reports delay and closeDelay on dify-ui tooltip, popover, infotip and menu parts', () => {
  expect(
    lint([
      'import { ContextMenuSubmenuTrigger } from "@langgenius/dify-ui/context-menu"',
      'import { InfotipTrigger } from "@langgenius/dify-ui/infotip"',
      'import { MenuSubmenuTrigger, MenuTrigger } from "@langgenius/dify-ui/menu"',
      'import { PopoverTrigger } from "@langgenius/dify-ui/popover"',
      'import { TooltipProvider, TooltipTrigger } from "@langgenius/dify-ui/tooltip"',
      'const a = <TooltipProvider delay={300} />',
      'const b = <TooltipTrigger closeDelay={200} />',
      'const c = <PopoverTrigger openOnHover delay={300} />',
      'const d = <InfotipTrigger closeDelay={100} />',
      'const e = <MenuTrigger delay={0} />',
      'const f = <MenuSubmenuTrigger closeDelay={100} />',
      'const g = <ContextMenuSubmenuTrigger delay={0} />',
    ]),
  ).toEqual([6, 7, 8, 9, 10, 11, 12])
})

it('reports each delay attribute on aliased and namespace-imported parts', () => {
  expect(
    lint([
      'import { PopoverTrigger as Trigger } from "@langgenius/dify-ui/popover"',
      'import * as TooltipPrimitive from "@langgenius/dify-ui/tooltip"',
      'const a = <Trigger',
      '  delay={150}',
      '  closeDelay={150}',
      '/>',
      'const b = <TooltipPrimitive.TooltipTrigger delay={0} />',
    ]),
  ).toEqual([4, 5, 7])
})

it('allows PreviewCard delays, other props, other parts and non-dify-ui triggers', () => {
  expect(
    lint([
      'import { PopoverContent, PopoverTrigger } from "@langgenius/dify-ui/popover"',
      'import { PreviewCardTrigger } from "@langgenius/dify-ui/preview-card"',
      'import { Tooltip } from "@langgenius/dify-ui/tooltip"',
      'import { PopoverTrigger as LocalTrigger } from "./popover"',
      'import type { TooltipTrigger } from "@langgenius/dify-ui/tooltip"',
      'const a = <PreviewCardTrigger delay={150} closeDelay={150} />',
      'const b = <PopoverTrigger openOnHover />',
      'const c = <PopoverContent delay={0} />',
      'const d = <Tooltip delay={0} />',
      'const e = <LocalTrigger delay={0} />',
      'const f = <TooltipTrigger delay={0} />',
    ]),
  ).toEqual([])
})
