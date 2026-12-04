import type {
  ColorGroupView,
  ColorScaleSection,
  ColorSurfaces,
  ColorTokenRow,
  ContrastValue,
  PaletteToken,
  ThemeValue,
} from '../pipeline/foundations/colors'
import type { ShadowToken } from '../pipeline/foundations/shadows'
import type { ThemeKey, TypeStyle } from '../pipeline/foundations/typography'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { asMarkdown } from 'fumadocs-core/server'
import * as React from 'react'
import {
  colorGroupMarkdown,
  paletteMarkdown,
  shadowsMarkdown,
  themeKeysMarkdown,
  typeScaleMarkdown,
} from '../pipeline/foundations/markdown'
import { CopyButton } from './copy-button'
import { InlineCode } from './inline-code'
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRow } from './table'

type SwatchProps = {
  value: ThemeValue
  surface?: string
  className?: string
}

function Swatch({ value, surface, className }: SwatchProps) {
  return (
    <span
      aria-hidden="true"
      className={cn('inline-flex shrink-0 rounded-[0.625rem]', surface && 'p-1')}
      style={{ background: surface }}
    >
      <span
        data-translucent={value.translucent ? '' : undefined}
        className={cn(
          'size-8 overflow-hidden rounded-lg border border-divider-regular data-translucent:bg-[repeating-conic-gradient(rgb(128_128_128/0.3)_0_25%,transparent_0_50%)] data-translucent:bg-[length:8px_8px]',
          className,
        )}
      >
        <span className="block size-full" style={{ background: value.value }} />
      </span>
    </span>
  )
}

function TokenName({ name }: { name: string }) {
  return (
    <span className="flex items-center justify-between gap-2">
      <InlineCode className="min-w-0">{name}</InlineCode>
      <CopyButton text={name} aria-label={`Copy ${name}`} className="shrink-0" />
    </span>
  )
}

function ColorValue({ value, surface }: { value: ThemeValue; surface?: string }) {
  return (
    <span className="flex items-center gap-3">
      <Swatch value={value} surface={surface} />
      <span className="docs-small min-w-0 font-mono text-text-tertiary">{value.value}</span>
    </span>
  )
}

function ContrastLine({ theme, contrast }: { theme: string; contrast: ContrastValue }) {
  return (
    <span className="block">
      {theme} {contrast.ratio}:1
      {contrast.decorative && (
        <span className="docs-label block text-text-tertiary normal-case">Decorative only</span>
      )}
    </span>
  )
}

type ColorTokenTableProps = {
  tokens: ColorTokenRow[]
  surfaces: ColorSurfaces
}

function ColorTokenTable({ tokens, surfaces }: ColorTokenTableProps) {
  const withContrast = tokens.some((token) => token.contrast)
  return (
    <Table className="table-fixed">
      <colgroup>
        <col className={withContrast ? 'w-[30%]' : 'w-[36%]'} />
        <col />
        <col />
        {withContrast && <col className="w-[18%]" />}
      </colgroup>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">Token</TableHeaderCell>
          <TableHeaderCell scope="col">Light</TableHeaderCell>
          <TableHeaderCell scope="col">Dark</TableHeaderCell>
          {withContrast && <TableHeaderCell scope="col">Contrast</TableHeaderCell>}
        </TableRow>
      </TableHead>
      <TableBody>
        {tokens.map((token) => (
          <TableRow key={token.name}>
            <TableHeaderCell scope="row" className="align-middle">
              <TokenName name={token.name} />
            </TableHeaderCell>
            <TableCell className="align-middle">
              <ColorValue value={token.light} surface={surfaces.light} />
            </TableCell>
            <TableCell className="align-middle">
              <ColorValue value={token.dark} surface={surfaces.dark} />
            </TableCell>
            {token.contrast && (
              <TableCell className="align-middle">
                <ContrastLine theme="Light" contrast={token.contrast.light} />
                <ContrastLine theme="Dark" contrast={token.contrast.dark} />
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ColorScaleTable({
  section,
  surfaces,
}: {
  section: ColorScaleSection
  surfaces: ColorSurfaces
}) {
  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">Family</TableHeaderCell>
          {section.steps.map((step) => (
            <TableHeaderCell key={step} scope="col" className="text-center">
              {step}
            </TableHeaderCell>
          ))}
        </TableRow>
      </TableHead>
      <TableBody>
        {section.families.map((family) => (
          <TableRow key={family.prefix}>
            <TableHeaderCell scope="row" className="align-middle">
              <span className="block">{family.name}</span>
              <InlineCode className="docs-small">{`${family.prefix}*`}</InlineCode>
            </TableHeaderCell>
            {family.cells.map((cell, index) => (
              <TableCell key={section.steps[index]} className="px-1.5 text-center align-middle">
                {cell ? (
                  <React.Fragment>
                    <span
                      className="inline-flex flex-col overflow-hidden rounded-[0.625rem]"
                      title={`${cell.name}\nLight ${cell.light.value}\nDark ${cell.dark.value}`}
                    >
                      <Swatch value={cell.light} surface={surfaces.light} className="size-6" />
                      <Swatch value={cell.dark} surface={surfaces.dark} className="size-6" />
                    </span>
                    <span className="sr-only">
                      {`${cell.name}: light ${cell.light.value}, dark ${cell.dark.value}`}
                    </span>
                  </React.Fragment>
                ) : (
                  <span className="text-text-quaternary">—</span>
                )}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return <h3 className="docs-h3 mt-8 mb-3 text-text-primary">{children}</h3>
}

function tokenCount(view: ColorGroupView) {
  return view.sections.reduce(
    (count, section) => count + (section.kind === 'table' ? section.tokens.length : 0),
    0,
  )
}

function ColorSections({ view }: { view: ColorGroupView }) {
  return view.sections.map((section) => (
    <section key={section.title ?? ''} className="flex min-w-0 flex-col">
      {section.title && <SectionHeading>{section.title}</SectionHeading>}
      {section.kind === 'scale' ? (
        <ColorScaleTable section={section} surfaces={view.surfaces} />
      ) : (
        <ColorTokenTable tokens={section.tokens} surfaces={view.surfaces} />
      )}
    </section>
  ))
}

const disclosureTriggerClassName =
  'group flex w-full items-center gap-2 rounded-lg py-2.5 text-start text-text-primary hover:text-text-accent'

function DisclosureIcon() {
  return (
    <span
      aria-hidden="true"
      className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-100 ease-out group-data-panel-open:rotate-90 motion-reduce:transition-none rtl:-scale-x-100 rtl:group-data-panel-open:-rotate-90"
    />
  )
}

function CountLabel({ count }: { count: number }) {
  return (
    <span className="docs-small font-normal text-text-tertiary">
      {count} {count === 1 ? 'token' : 'tokens'}
    </span>
  )
}

function ComponentSections({ view }: { view: ColorGroupView }) {
  return (
    <div className="border-t border-divider-subtle">
      {view.sections.map((section) =>
        section.kind === 'table' ? (
          <Collapsible key={section.title} className="border-b border-divider-subtle">
            <h3 className="docs-body font-semibold">
              <CollapsibleTrigger className={disclosureTriggerClassName}>
                <DisclosureIcon />
                {section.title}
                <CountLabel count={section.tokens.length} />
              </CollapsibleTrigger>
            </h3>
            <CollapsiblePanel hiddenUntilFound>
              <div className="pb-4">
                <ColorTokenTable tokens={section.tokens} surfaces={view.surfaces} />
              </div>
            </CollapsiblePanel>
          </Collapsible>
        ) : null,
      )}
    </div>
  )
}

function UsageLine({ usage }: { usage: string[] }) {
  return (
    <p className="docs-small text-text-tertiary">
      Use as{' '}
      {usage.map((utility, index) => (
        <span key={utility}>
          {index > 0 && ', '}
          <InlineCode>{utility}</InlineCode>
        </span>
      ))}
      .
    </p>
  )
}

function ColorTokens({ view }: { view: ColorGroupView }) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return colorGroupMarkdown(view)
  if (view.group === 'product')
    return (
      <div data-block="" className="flex min-w-0 flex-col gap-3">
        <p>{view.description}</p>
        <UsageLine usage={view.usage} />
        <Collapsible className="border-y border-divider-subtle">
          <CollapsibleTrigger className={cn(disclosureTriggerClassName, 'docs-body font-semibold')}>
            <DisclosureIcon />
            Product-specific tokens
            <CountLabel count={tokenCount(view)} />
          </CollapsibleTrigger>
          <CollapsiblePanel hiddenUntilFound>
            <div className="pb-6">
              <ColorSections view={view} />
            </div>
          </CollapsiblePanel>
        </Collapsible>
      </div>
    )
  return (
    <div data-block="" className="flex min-w-0 flex-col gap-3">
      <UsageLine usage={view.usage} />
      {view.group === 'components' ? (
        <ComponentSections view={view} />
      ) : (
        <ColorSections view={view} />
      )}
    </div>
  )
}

function ColorPalette({ tokens }: { tokens: PaletteToken[] }) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return paletteMarkdown(tokens)
  return (
    <div data-block="" className="flex min-w-0 flex-col gap-3">
      <UsageLine usage={['bg-{token}', 'text-{token}', 'border-{token}']} />
      <Table>
        <TableHead>
          <TableRow>
            <TableHeaderCell scope="col">Token</TableHeaderCell>
            <TableHeaderCell scope="col">Value</TableHeaderCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {tokens.map((token) => (
            <TableRow key={token.name}>
              <TableHeaderCell scope="row" className="align-middle">
                <TokenName name={token.name} />
              </TableHeaderCell>
              <TableCell className="align-middle">
                <ColorValue value={token.value} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function TypeScale({ styles }: { styles: TypeStyle[] }) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return typeScaleMarkdown(styles)
  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">Utility</TableHeaderCell>
          <TableHeaderCell scope="col">Size</TableHeaderCell>
          <TableHeaderCell scope="col">Weight</TableHeaderCell>
          <TableHeaderCell scope="col">Line height</TableHeaderCell>
          <TableHeaderCell scope="col">Sample</TableHeaderCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {styles.map((style) => (
          <TableRow key={style.name}>
            <TableHeaderCell scope="row" className="align-middle">
              <TokenName name={style.name} />
            </TableHeaderCell>
            <TableCell className="align-middle font-mono">{style.fontSize}</TableCell>
            <TableCell className="align-middle font-mono">{style.fontWeight}</TableCell>
            <TableCell className="align-middle font-mono">{style.lineHeight}</TableCell>
            <TableCell className="align-middle whitespace-nowrap text-text-primary">
              <span
                style={{
                  fontSize: style.fontSize,
                  fontWeight: style.fontWeight,
                  lineHeight: style.lineHeight,
                  textTransform: style.textTransform ?? undefined,
                }}
              >
                The quick brown fox
              </span>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ThemeKeys({ keys }: { keys: ThemeKey[] }) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return themeKeysMarkdown(keys)
  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">Theme key</TableHeaderCell>
          <TableHeaderCell scope="col">Value</TableHeaderCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {keys.map((key) => (
          <TableRow key={key.name}>
            <TableHeaderCell scope="row">
              <InlineCode>{`--${key.name}`}</InlineCode>
            </TableHeaderCell>
            <TableCell className="font-mono">{key.value}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ShadowGrid({ shadows }: { shadows: ShadowToken[] }) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return shadowsMarkdown(shadows)
  return (
    <div data-block="">
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-6 gap-y-10">
        {shadows.map((shadow) => (
          <li key={shadow.name}>
            <figure className="flex flex-col gap-3">
              <div
                className="h-24 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg"
                style={{ boxShadow: shadow.value }}
              />
              <figcaption className="flex items-start justify-between gap-2">
                <span className="flex min-w-0 flex-col gap-1">
                  <InlineCode className="self-start">{shadow.name}</InlineCode>
                  {shadow.themed && (
                    <span className="docs-small text-text-tertiary">Uses theme colors</span>
                  )}
                </span>
                <CopyButton text={shadow.name} aria-label={`Copy ${shadow.name}`} />
              </figcaption>
            </figure>
          </li>
        ))}
      </ul>
    </div>
  )
}

const foundationComponents = { ColorPalette, ColorTokens, ShadowGrid, ThemeKeys, TypeScale }

export { foundationComponents }
