import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import * as React from 'react'
import { insetFocusRingClassName } from './focus'
import { revealCurrent } from './side-nav'

type TocEntry = {
  id: string
  title: React.ReactNode
  depth: 2 | 3
}

type TocNode = TocEntry & {
  children: TocEntry[]
}

const TocContext = React.createContext<{ active: string | null; lock: (id: string) => void }>({
  active: null,
  lock: () => {},
})

const TocTitleIdContext = React.createContext<string | undefined>(undefined)

function findActive(ids: string[]) {
  const headings = ids.flatMap((id) => {
    const element = document.getElementById(id)
    return element ? [element] : []
  })
  if (headings.length === 0) return null
  const root = document.documentElement
  if (window.scrollY + window.innerHeight >= root.scrollHeight - 2)
    return headings.at(-1)?.id ?? null
  const threshold = (Number.parseFloat(getComputedStyle(root).scrollPaddingTop) || 0) + 1
  let active = headings[0]?.id ?? null
  for (const heading of headings) {
    if (heading.getBoundingClientRect().top <= threshold) active = heading.id
    else break
  }
  return active
}

function useActiveHeading(ids: string[]) {
  const [active, setActive] = React.useState<string | null>(null)
  const lockedRef = React.useRef<string | null>(null)
  const key = ids.join('\n')

  React.useEffect(() => {
    const headingIds = key.split('\n')
    let frame = 0
    const update = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        if (lockedRef.current === null) setActive(findActive(headingIds))
      })
    }
    update()
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
    }
  }, [key])

  const releaseRef = React.useRef<(() => void) | null>(null)
  React.useEffect(() => () => releaseRef.current?.(), [])

  const lock = React.useCallback((id: string) => {
    releaseRef.current?.()
    lockedRef.current = id
    setActive(id)
    let timeout: ReturnType<typeof setTimeout>
    const release = () => {
      clearTimeout(timeout)
      window.removeEventListener('scrollend', release)
      lockedRef.current = null
      releaseRef.current = null
    }
    timeout = setTimeout(release, 1000)
    window.addEventListener('scrollend', release, { once: true })
    releaseRef.current = release
  }, [])

  return { active, lock }
}

function nestEntries(entries: TocEntry[]) {
  const nodes: TocNode[] = []
  for (const entry of entries) {
    const parent = nodes.at(-1)
    if (entry.depth === 3 && parent) parent.children.push(entry)
    else nodes.push({ ...entry, children: [] })
  }
  return nodes
}

function Toc({ entries, className }: { entries: TocEntry[]; className?: string }) {
  const titleId = React.useId()
  const viewportRef = React.useRef<HTMLDivElement>(null)
  const { active, lock } = useActiveHeading(entries.map((entry) => entry.id))

  React.useEffect(() => {
    if (active) revealCurrent(viewportRef.current, `a[href="#${CSS.escape(active)}"]`)
  }, [active])

  const tocContextValue = React.useMemo(() => ({ active, lock }), [active, lock])

  if (entries.length < 2) return null

  return (
    <TocContext value={tocContextValue}>
      <TocTitleIdContext value={titleId}>
        <nav aria-labelledby={titleId} className={cn('flex min-h-0 flex-col', className)}>
          <TocTitle>On this page</TocTitle>
          <ScrollArea className="min-h-0 flex-1">
            <ScrollAreaViewport
              ref={viewportRef}
              className="docs-scroll-fade relative data-has-overflow-y:overscroll-y-contain"
            >
              <ScrollAreaContent style={{ minWidth: 0 }} className="pe-6 pt-1 pb-6">
                <TocList>
                  {nestEntries(entries).map((node) => (
                    <TocItem key={node.id}>
                      <TocLink id={node.id}>{node.title}</TocLink>
                      {node.children.length > 0 && (
                        <TocList className="border-s-0 ps-3">
                          {node.children.map((child) => (
                            <TocItem key={child.id}>
                              <TocLink id={child.id} nested>
                                {child.title}
                              </TocLink>
                            </TocItem>
                          ))}
                        </TocList>
                      )}
                    </TocItem>
                  ))}
                </TocList>
              </ScrollAreaContent>
            </ScrollAreaViewport>
            <ScrollAreaScrollbar orientation="vertical" className="py-1">
              <ScrollAreaThumb />
            </ScrollAreaScrollbar>
          </ScrollArea>
        </nav>
      </TocTitleIdContext>
    </TocContext>
  )
}

function TocTitle({ className, ...props }: React.ComponentProps<'p'>) {
  const id = React.use(TocTitleIdContext)
  return <p id={id} className={cn('docs-label mb-2 text-text-tertiary', className)} {...props} />
}

function TocList({ className, ...props }: React.ComponentProps<'ul'>) {
  return <ul className={cn('border-s border-divider-subtle', className)} {...props} />
}

function TocItem(props: React.ComponentProps<'li'>) {
  return <li {...props} />
}

type TocLinkProps = {
  id: string
  nested?: boolean
  children: React.ReactNode
}

function TocLink({ id, nested = false, children }: TocLinkProps) {
  const { active, lock } = React.use(TocContext)
  return (
    <a
      href={`#${id}`}
      aria-current={active === id ? 'location' : undefined}
      onClick={() => lock(id)}
      className={cn(
        'docs-small relative block rounded-xs py-1 ps-3 wrap-break-word text-text-tertiary hover:text-text-primary active:text-text-primary',
        'aria-[current=location]:font-medium aria-[current=location]:text-text-primary aria-[current=location]:before:absolute aria-[current=location]:before:inset-y-1 aria-[current=location]:before:w-0.5 aria-[current=location]:before:bg-state-accent-solid forced-colors:aria-[current=location]:before:border-s-2 forced-colors:aria-[current=location]:before:border-[Highlight]',
        nested
          ? 'aria-[current=location]:before:-inset-s-3.25'
          : 'aria-[current=location]:before:-inset-s-px',
        insetFocusRingClassName,
      )}
    >
      {children}
    </a>
  )
}

export { Toc }
export type { TocEntry }
