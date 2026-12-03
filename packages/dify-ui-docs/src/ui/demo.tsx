import { Alert, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import * as React from 'react'
import { BareCodeContext, CodeBlockHeader, CodeBlockTitle, readCode } from './code-block'
import { CopyButton } from './copy-button'

const collapsedLineLimit = 8

type DemoSourceFile = {
  name: string
  lines: number
  code: React.ReactNode
}

function Demo({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-demo=""
      className={cn(
        'min-w-0 overflow-clip rounded-xl border border-divider-regular bg-background-default',
        className,
      )}
      {...props}
    />
  )
}

type DemoErrorBoundaryState = {
  error: Error | null
}

class DemoErrorBoundary extends React.Component<
  { children: React.ReactNode },
  DemoErrorBoundaryState
> {
  override state: DemoErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: unknown): DemoErrorBoundaryState {
    return { error: error instanceof Error ? error : new Error(String(error)) }
  }

  override render() {
    if (!this.state.error) return this.props.children
    return (
      <Alert type="error" className="w-full">
        <AlertTitle>This demo failed to render.</AlertTitle>
        {import.meta.env.DEV && <AlertDescription>{this.state.error.message}</AlertDescription>}
      </Alert>
    )
  }
}

function DemoPreview({ className, children, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-docs-demo=""
      className={cn(
        'flex min-h-40 flex-wrap content-center items-center-safe justify-center-safe gap-4 overflow-x-auto overscroll-x-contain bg-background-default p-6 sm:p-10',
        className,
      )}
      {...props}
    >
      <DemoErrorBoundary>{children}</DemoErrorBoundary>
    </div>
  )
}

type DemoCodeProps = {
  file: DemoSourceFile
  expanded: boolean
}

function DemoCode({ file, expanded }: DemoCodeProps) {
  const triggerRef = React.useRef<HTMLButtonElement>(null)
  const collapsible = file.lines > collapsedLineLimit
  const collapsed = collapsible && !expanded

  const pendingTopRef = React.useRef<number | null>(null)

  React.useLayoutEffect(() => {
    const before = pendingTopRef.current
    pendingTopRef.current = null
    const trigger = triggerRef.current
    if (!collapsed || before === null || !trigger) return
    window.scrollBy({ top: trigger.getBoundingClientRect().top - before, behavior: 'instant' })
  }, [collapsed])

  const bareCode = React.useMemo(
    () => ({
      label: file.name,
      preClassName: collapsible && expanded ? 'pb-13' : undefined,
    }),
    [file.name, collapsible, expanded],
  )

  return (
    <div className="relative flex flex-col">
      <CollapsiblePanel
        keepMounted
        hidden={false}
        inert={collapsed}
        className={cn(
          'h-auto overflow-visible transition-none data-ending-style:h-auto data-starting-style:h-auto',
          collapsed && 'max-h-[calc(7*1.7*0.875rem+1.5rem)] overflow-hidden',
        )}
      >
        <BareCodeContext value={bareCode}>{file.code}</BareCodeContext>
      </CollapsiblePanel>
      {collapsed && (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-linear-to-b from-transparent to-background-section"
        />
      )}
      {collapsible && (
        <div
          className={cn(
            'pointer-events-none flex justify-center',
            collapsed ? 'absolute inset-x-0 bottom-3' : 'sticky bottom-4 -mt-10 mb-4',
          )}
        >
          <CollapsibleTrigger
            ref={triggerRef}
            onClick={() => {
              if (expanded)
                pendingTopRef.current = triggerRef.current?.getBoundingClientRect().top ?? null
            }}
            render={
              <Button
                variant="secondary"
                size="small"
                className="pointer-events-auto gap-0.5 rounded-full pe-2"
              />
            }
          >
            {expanded ? 'Hide code' : 'Show code'}
            <span
              aria-hidden="true"
              className="i-ri-arrow-down-s-line size-4 transition-transform duration-200 ease-out in-data-panel-open:rotate-180 motion-reduce:transition-none"
            />
          </CollapsibleTrigger>
        </div>
      )}
    </div>
  )
}

type DemoSourceProps = {
  files: DemoSourceFile[]
}

function DemoSource({ files }: DemoSourceProps) {
  const figureRef = React.useRef<HTMLElement>(null)
  const [expanded, setExpanded] = React.useState(false)
  const [first] = files
  const [active, setActive] = React.useState(first?.name ?? '')
  if (!first) return null
  const multiple = files.length > 1

  const copyButton = (
    <CopyButton
      text={() =>
        readCode(
          figureRef.current?.querySelector<HTMLPreElement>(
            multiple ? '[role="tabpanel"]:not([hidden]) pre' : 'pre',
          ),
        )
      }
      aria-label="Copy code"
    />
  )

  return (
    <Collapsible
      open={expanded}
      onOpenChange={setExpanded}
      render={<figure ref={figureRef} aria-label={multiple ? 'Source code' : undefined} />}
      className="border-t border-divider-regular bg-background-section"
    >
      {multiple ? (
        <Tabs
          value={active}
          onValueChange={(value: string) => {
            setActive(value)
            setExpanded(true)
          }}
        >
          <CodeBlockHeader>
            <TabsList aria-label="Files" className="-mb-px gap-4 self-stretch">
              {files.map((file) => (
                <TabsTab
                  key={file.name}
                  value={file.name}
                  className="docs-small py-0 not-data-active:hover:text-text-secondary"
                >
                  {file.name}
                </TabsTab>
              ))}
              <TabsIndicator />
            </TabsList>
            {copyButton}
          </CodeBlockHeader>
          {files.map((file) => (
            <TabsPanel key={file.name} value={file.name} tabIndex={-1}>
              <DemoCode file={file} expanded={expanded} />
            </TabsPanel>
          ))}
        </Tabs>
      ) : (
        <React.Fragment>
          <CodeBlockHeader>
            <CodeBlockTitle>{first.name}</CodeBlockTitle>
            {copyButton}
          </CodeBlockHeader>
          <DemoCode file={first} expanded={expanded} />
        </React.Fragment>
      )}
    </Collapsible>
  )
}

export { Demo, DemoCode, DemoPreview, DemoSource }
export type { DemoSourceFile }
