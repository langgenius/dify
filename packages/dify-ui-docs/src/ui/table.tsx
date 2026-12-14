import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { insetFocusRingClassName } from './focus'

const TableCaptionIdContext = React.createContext<string | undefined>(undefined)

type ScrollRegion = {
  label: string | undefined
  labelledBy: string | undefined
}

function findPrecedingHeading(element: Element) {
  for (
    let node: Element | null = element;
    node && node !== document.body;
    node = node.parentElement
  ) {
    for (
      let sibling = node.previousElementSibling;
      sibling;
      sibling = sibling.previousElementSibling
    ) {
      if (/^H[2-4]$/.test(sibling.tagName)) return sibling
    }
  }
  return null
}

function readScrollRegion(wrapper: HTMLDivElement, captionId: string): ScrollRegion | null {
  if (wrapper.scrollWidth <= wrapper.clientWidth) return null
  if (wrapper.querySelector('caption')) return { label: undefined, labelledBy: captionId }
  const heading = findPrecedingHeading(wrapper)
  if (heading?.id) return { label: undefined, labelledBy: heading.id }
  if (heading?.textContent) return { label: heading.textContent.trim(), labelledBy: undefined }
  const headers = Array.from(
    wrapper.querySelectorAll('thead th'),
    (header) => header.textContent?.trim() ?? '',
  ).filter(Boolean)
  return { label: `Table: ${headers.join(', ')}`, labelledBy: undefined }
}

type TableProps = React.ComponentProps<'table'>

function Table({ className, children, ...props }: TableProps) {
  const captionId = React.useId()
  const wrapperRef = React.useRef<HTMLDivElement>(null)
  const [region, setRegion] = React.useState<ScrollRegion | null>(null)

  React.useEffect(() => {
    const wrapper = wrapperRef.current
    if (!wrapper) return
    const update = () => {
      const next = readScrollRegion(wrapper, captionId)
      setRegion((current) =>
        current?.label === next?.label && current?.labelledBy === next?.labelledBy ? current : next,
      )
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(wrapper)
    return () => observer.disconnect()
  }, [captionId])

  return (
    <TableCaptionIdContext value={captionId}>
      <div
        ref={wrapperRef}
        data-table=""
        className={cn(
          'relative max-w-full min-w-0 overflow-x-auto overscroll-x-contain',
          insetFocusRingClassName,
        )}
        {...(region && {
          role: 'region',
          tabIndex: 0,
          'aria-label': region.label,
          'aria-labelledby': region.labelledBy,
        })}
      >
        <table
          className={cn(
            'docs-small w-full border-separate border-spacing-0 rounded-xl border border-divider-regular text-text-secondary',
            className,
          )}
          {...props}
        >
          {children}
        </table>
      </div>
    </TableCaptionIdContext>
  )
}

function TableCaption({ className, ...props }: React.ComponentProps<'caption'>) {
  const id = React.use(TableCaptionIdContext)
  return (
    <caption
      id={id}
      className={cn('docs-label pb-2 text-start text-text-tertiary', className)}
      {...props}
    />
  )
}

function TableHead(props: React.ComponentProps<'thead'>) {
  return <thead {...props} />
}

function TableBody(props: React.ComponentProps<'tbody'>) {
  return <tbody {...props} />
}

function TableRow(props: React.ComponentProps<'tr'>) {
  return <tr {...props} />
}

type TableHeaderCellProps = React.ComponentProps<'th'> & {
  scope: 'col' | 'row'
}

function TableHeaderCell({ className, scope, ...props }: TableHeaderCellProps) {
  return (
    <th
      scope={scope}
      className={cn(
        'px-3 text-start align-top',
        scope === 'col'
          ? 'docs-label py-2 text-text-tertiary'
          : 'border-t border-divider-subtle py-2.5 font-normal text-text-primary',
        className,
      )}
      {...props}
    />
  )
}

function TableCell({ className, ...props }: React.ComponentProps<'td'>) {
  return (
    <td
      className={cn('border-t border-divider-subtle px-3 py-2.5 align-top', className)}
      {...props}
    />
  )
}

export { Table, TableBody, TableCaption, TableCell, TableHead, TableHeaderCell, TableRow }
