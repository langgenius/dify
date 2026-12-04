import type { ApiAttribute, ApiFunctionView, ApiPartView, ApiPropView } from '../data/api-reference'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { asMarkdown } from 'fumadocs-core/server'
import * as React from 'react'
import { apiReferenceToMarkdown } from '../pipeline/api/markdown'
import { CodeBlockPre } from './code-block'
import { InlineCode, SyntaxCode } from './inline-code'
import { TextLink } from './link'
import { RichTextView } from './rich-text'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
} from './table'

function propAnchor(part: string, prop: string) {
  return `${part}-${prop}`.toLowerCase()
}

function inheritedDocsLabel(part: ApiPartView) {
  return `Base UI ${part.inherited?.part ?? part.name} docs`
}

function currentHash() {
  return decodeURIComponent(window.location.hash.slice(1))
}

function useHashMatch(match: (hash: string) => boolean, onMatch: () => void) {
  const latestRef = React.useRef({ match, onMatch })
  React.useEffect(() => {
    latestRef.current = { match, onMatch }
  })
  React.useEffect(() => {
    const check = () => {
      if (latestRef.current.match(currentHash())) latestRef.current.onMatch()
    }
    check()
    window.addEventListener('hashchange', check)
    return () => window.removeEventListener('hashchange', check)
  }, [])
}

function NoValue({ label }: { label: string }) {
  return (
    <React.Fragment>
      <span aria-hidden="true" className="text-text-quaternary">
        —
      </span>
      <span className="sr-only">{label}</span>
    </React.Fragment>
  )
}

function isInteractiveTarget(target: EventTarget) {
  return target instanceof Element && target.closest('a, button, input, [tabindex]') !== null
}

type PropRowsProps = {
  part: string
  prop: ApiPropView
  hidden?: boolean
  id?: string
  colSpan: number
}

function PropRows({ part, prop, hidden, id, colSpan }: PropRowsProps) {
  const anchor = propAnchor(part, prop.name)
  const [open, setOpen] = React.useState(false)
  const triggerRef = React.useRef<HTMLButtonElement>(null)

  useHashMatch(
    (hash) => hash === anchor,
    () => setOpen(true),
  )

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      render={<tbody id={id} hidden={hidden} data-prop={prop.name} />}
      className="table-row-group"
    >
      <TableRow
        className="cursor-pointer hover:bg-state-base-hover"
        onClick={(event) => {
          if (isInteractiveTarget(event.target)) return
          if (window.getSelection()?.toString()) return
          triggerRef.current?.click()
        }}
      >
        <TableHeaderCell scope="row">
          <InlineCode id={anchor}>{prop.name}</InlineCode>
          {prop.required && (
            <React.Fragment>
              <span aria-hidden="true" className="ms-0.5 text-text-destructive">
                *
              </span>
              <span className="sr-only"> required</span>
            </React.Fragment>
          )}
        </TableHeaderCell>
        <TableCell className="max-w-0">
          <SyntaxCode tokens={prop.typeTokens} className="block truncate" />
        </TableCell>
        <TableCell className="max-w-0 max-sm:hidden">
          {prop.defaultTokens ? (
            <SyntaxCode tokens={prop.defaultTokens} className="block truncate" />
          ) : (
            <NoValue label="No default" />
          )}
        </TableCell>
        <TableCell className="py-2 pe-2 text-end">
          <CollapsibleTrigger
            ref={triggerRef}
            render={
              <IconButton size="sm" aria-label={`Details for ${prop.name}`}>
                <span
                  aria-hidden="true"
                  className="i-ri-arrow-down-s-line size-4 in-data-panel-open:rotate-180"
                />
              </IconButton>
            }
          />
        </TableCell>
      </TableRow>
      <TableRow className="not-has-data-open:hidden">
        <TableCell colSpan={colSpan} className="border-t-0 pt-0">
          <CollapsiblePanel className="h-auto transition-none data-ending-style:h-auto data-starting-style:h-auto">
            <dl className="grid gap-x-6 gap-y-2 rounded-lg bg-background-section px-3 py-2.5 sm:grid-cols-[6rem_minmax(0,1fr)]">
              <dt className="docs-label text-text-tertiary sm:pt-0.5">Description</dt>
              <dd className="min-w-0 text-text-secondary [&>p+p]:mt-2">
                {prop.deprecated && <p className="font-semibold text-text-warning">Deprecated.</p>}
                {prop.description.length > 0 ? (
                  <RichTextView value={prop.description} />
                ) : (
                  <p className="text-text-tertiary">No description.</p>
                )}
              </dd>
              <dt className="docs-label text-text-tertiary sm:pt-0.5">Type</dt>
              <dd className="min-w-0">
                <SyntaxCode tokens={prop.typeTokens} className="block wrap-break-word" />
              </dd>
              <dt className="docs-label text-text-tertiary sm:pt-0.5">Default</dt>
              <dd className="min-w-0">
                {prop.defaultTokens ? (
                  <SyntaxCode tokens={prop.defaultTokens} className="block wrap-break-word" />
                ) : (
                  <span className="text-text-tertiary">No default.</span>
                )}
              </dd>
            </dl>
          </CollapsiblePanel>
        </TableCell>
      </TableRow>
    </Collapsible>
  )
}

function InheritedProps({ part, colSpan }: { part: ApiPartView; colSpan: number }) {
  const [open, setOpen] = React.useState(false)
  const groupId = React.useId()
  const inherited = part.inherited
  const anchors = new Set(inherited?.props.map((prop) => propAnchor(part.name, prop.name)))

  useHashMatch(
    (hash) => anchors.has(hash),
    () => {
      setOpen(true)
      requestAnimationFrame(() => document.getElementById(currentHash())?.scrollIntoView())
    },
  )

  if (!inherited) return null
  const ids = inherited.props.map((_, index) => `${groupId}-${index}`)

  return (
    <React.Fragment>
      <TableBody>
        <TableRow>
          <TableCell colSpan={colSpan} className="py-1.5">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <Button
                variant="ghost"
                size="small"
                aria-expanded={open}
                aria-controls={ids.join(' ')}
                onClick={() => setOpen(!open)}
              >
                Inherited from Base UI ({inherited.props.length})
                <span
                  aria-hidden="true"
                  className={cn('i-ri-arrow-down-s-line size-4', open && 'rotate-180')}
                />
              </Button>
              <TextLink href={inherited.url} className="inline-flex min-h-6 items-center">
                {inheritedDocsLabel(part)}
              </TextLink>
            </div>
          </TableCell>
        </TableRow>
      </TableBody>
      {inherited.props.map((prop, index) => (
        <PropRows
          key={prop.name}
          part={part.name}
          prop={prop}
          id={ids[index]}
          hidden={!open}
          colSpan={colSpan}
        />
      ))}
    </React.Fragment>
  )
}

function PassthroughProps({ part }: { part: ApiPartView }) {
  const colSpan = useMediaQuery('(width < 40rem)', {}) ? 3 : 4
  const [open, setOpen] = React.useState(false)
  const tableId = React.useId()
  const inherited = part.inherited
  const anchors = new Set(inherited?.props.map((prop) => propAnchor(part.name, prop.name)))

  useHashMatch(
    (hash) => anchors.has(hash),
    () => {
      setOpen(true)
      requestAnimationFrame(() => document.getElementById(currentHash())?.scrollIntoView())
    },
  )

  if (!inherited) return null

  return (
    <div className="flex flex-col gap-3">
      <div>
        <Button
          variant="secondary"
          size="small"
          aria-expanded={open}
          aria-controls={tableId}
          onClick={() => setOpen(!open)}
        >
          Inherited from Base UI ({inherited.props.length})
          <span
            aria-hidden="true"
            className={cn('i-ri-arrow-down-s-line size-4', open && 'rotate-180')}
          />
        </Button>
      </div>
      <div id={tableId} hidden={!open}>
        <Table className="table-fixed">
          <TableCaption>Inherited props</TableCaption>
          <colgroup>
            <col className="w-[30%]" />
            <col />
            <col className="w-[18%] max-sm:hidden" />
            <col className="w-10" />
          </colgroup>
          <TableHead>
            <TableRow>
              <TableHeaderCell scope="col">Prop</TableHeaderCell>
              <TableHeaderCell scope="col">Type</TableHeaderCell>
              <TableHeaderCell scope="col" className="max-sm:hidden">
                Default
              </TableHeaderCell>
              <TableHeaderCell scope="col">
                <span className="sr-only">Details</span>
              </TableHeaderCell>
            </TableRow>
          </TableHead>
          {inherited.props.map((prop) => (
            <PropRows key={prop.name} part={part.name} prop={prop} colSpan={colSpan} />
          ))}
        </Table>
      </div>
    </div>
  )
}

function PropsTable({ part }: { part: ApiPartView }) {
  const colSpan = useMediaQuery('(width < 40rem)', {}) ? 3 : 4
  if (part.props.length === 0 && !part.inherited) return null
  if (part.props.length === 0 && part.inherited) return <PassthroughProps part={part} />
  return (
    <Table className="table-fixed">
      <TableCaption>Props</TableCaption>
      <colgroup>
        <col className="w-[30%]" />
        <col />
        <col className="w-[18%] max-sm:hidden" />
        <col className="w-10" />
      </colgroup>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">Prop</TableHeaderCell>
          <TableHeaderCell scope="col">Type</TableHeaderCell>
          <TableHeaderCell scope="col" className="max-sm:hidden">
            Default
          </TableHeaderCell>
          <TableHeaderCell scope="col">
            <span className="sr-only">Details</span>
          </TableHeaderCell>
        </TableRow>
      </TableHead>
      {part.props.map((prop) => (
        <PropRows key={prop.name} part={part.name} prop={prop} colSpan={colSpan} />
      ))}
      <InheritedProps part={part} colSpan={colSpan} />
    </Table>
  )
}

type AttributesTableProps = {
  caption: string
  header: string
  attributes: ApiAttribute[]
}

function AttributesTable({ caption, header, attributes }: AttributesTableProps) {
  if (attributes.length === 0) return null
  return (
    <Table className="table-fixed">
      <TableCaption>{caption}</TableCaption>
      <colgroup>
        <col className="w-[38%]" />
        <col />
      </colgroup>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">{header}</TableHeaderCell>
          <TableHeaderCell scope="col">Description</TableHeaderCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {attributes.map((attribute) => (
          <TableRow key={attribute.name}>
            <TableHeaderCell scope="row">
              <InlineCode className="wrap-anywhere">{attribute.name}</InlineCode>
            </TableHeaderCell>
            <TableCell className="[&>p+p]:mt-1">
              {attribute.type && (
                <p>
                  Values: <InlineCode>{attribute.type}</InlineCode>
                </p>
              )}
              {attribute.description.length > 0 ? (
                <RichTextView value={attribute.description} />
              ) : (
                <p className="text-text-tertiary">No description.</p>
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ApiPart({ part }: { part: ApiPartView }) {
  return (
    <div data-block="" className="flex flex-col gap-6">
      {(part.description.length > 0 || part.inherited) && (
        <div className="flex flex-col gap-2">
          <RichTextView value={part.description} />
          {part.inherited && (
            <p>
              <TextLink href={part.inherited.url} className="inline-flex min-h-6 items-center">
                {inheritedDocsLabel(part)}
              </TextLink>
            </p>
          )}
        </div>
      )}
      <PropsTable part={part} />
      {part.props.length === 0 && !part.inherited && (
        <p>Accepts the props of the element it renders.</p>
      )}
      {part.combinations.length > 0 && (
        <div className="flex flex-col gap-2">
          <p>Valid prop combinations:</p>
          <ul className="list-disc ps-6">
            {part.combinations.map((combination) => (
              <li key={combination.props.map((prop) => `${prop.name}:${prop.type}`).join(';')}>
                {combination.props.map((prop, index) => (
                  <React.Fragment key={prop.name}>
                    {index > 0 && ', '}
                    <InlineCode>
                      {prop.name}
                      {prop.required ? '' : '?'}: {prop.type}
                    </InlineCode>
                  </React.Fragment>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
      <AttributesTable
        caption="Data attributes"
        header="Attribute"
        attributes={part.dataAttributes}
      />
      <AttributesTable caption="CSS variables" header="Variable" attributes={part.cssVariables} />
    </div>
  )
}

type EntriesTableProps = {
  owner: string
  caption: string
  header: string
  entries: ApiPropView[]
}

function EntriesTable({ owner, caption, header, entries }: EntriesTableProps) {
  if (entries.length === 0) return null
  return (
    <Table className="table-fixed">
      <TableCaption>{caption}</TableCaption>
      <colgroup>
        <col className="w-[26%]" />
        <col className="w-[34%]" />
        <col />
      </colgroup>
      <TableHead>
        <TableRow>
          <TableHeaderCell scope="col">{header}</TableHeaderCell>
          <TableHeaderCell scope="col">Type</TableHeaderCell>
          <TableHeaderCell scope="col">Description</TableHeaderCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {entries.map((entry) => (
          <TableRow key={entry.name}>
            <TableHeaderCell scope="row">
              <InlineCode id={propAnchor(owner, entry.name.replace(/^\.\.\./, ''))}>
                {entry.name}
              </InlineCode>
              {entry.required && (
                <React.Fragment>
                  <span aria-hidden="true" className="ms-0.5 text-text-destructive">
                    *
                  </span>
                  <span className="sr-only"> required</span>
                </React.Fragment>
              )}
            </TableHeaderCell>
            <TableCell>
              <SyntaxCode tokens={entry.typeTokens} className="block wrap-break-word" />
            </TableCell>
            <TableCell className="[&>p+p]:mt-1">
              {entry.deprecated && <p className="font-semibold text-text-warning">Deprecated.</p>}
              {entry.description.length > 0 ? (
                <RichTextView value={entry.description} />
              ) : (
                <NoValue label="No description" />
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function ApiFunction({ fn }: { fn: ApiFunctionView }) {
  return (
    <div data-block="" className="flex flex-col gap-6">
      {fn.description.length > 0 && (
        <div className="flex flex-col gap-2">
          <RichTextView value={fn.description} />
        </div>
      )}
      <div className="min-w-0 rounded-xl border border-divider-regular bg-background-section">
        <CodeBlockPre label={`${fn.name} call signatures`}>
          <SyntaxCode tokens={fn.signatureTokens} className="whitespace-pre" />
        </CodeBlockPre>
      </div>
      <EntriesTable
        owner={fn.name}
        caption={fn.signature.includes('\n\n') ? 'Shared parameters' : 'Parameters'}
        header="Parameter"
        entries={fn.parameters}
      />
      {fn.returns && (
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <p className="docs-label text-text-tertiary">Returns</p>
            <div>
              <SyntaxCode tokens={fn.returns.typeTokens} className="wrap-break-word" />
            </div>
            {fn.returns.description.length > 0 && <RichTextView value={fn.returns.description} />}
          </div>
          {fn.returns.callSignatureTokens.length > 0 && (
            <div className="flex flex-col gap-2">
              <p className="docs-label text-text-tertiary">Call signatures</p>
              <ul className="flex flex-col gap-1.5">
                {fn.returns.callSignatureTokens.map((tokens, index) => (
                  <li key={fn.returns?.callSignatures[index]}>
                    <SyntaxCode tokens={tokens} className="wrap-break-word" />
                  </li>
                ))}
              </ul>
            </div>
          )}
          <EntriesTable
            owner={fn.name}
            caption="Return properties"
            header="Member"
            entries={fn.returns.members}
          />
        </div>
      )}
    </div>
  )
}

function ApiReference({
  parts = [],
  functions = [],
  children,
}: {
  parts?: ApiPartView[]
  functions?: ApiFunctionView[]
  children?: React.ReactNode
}) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return apiReferenceToMarkdown(parts, functions)
  return <React.Fragment>{children}</React.Fragment>
}

export { ApiFunction, ApiPart, ApiReference, propAnchor }
