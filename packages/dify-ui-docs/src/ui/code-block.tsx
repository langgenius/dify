import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import * as React from 'react'
import { CopyButton } from './copy-button'

const plainLanguages = new Set(['text', 'plaintext', 'txt'])

const CodeBlockPreContext = React.createContext<React.RefObject<HTMLPreElement | null> | null>(null)

type BareCodeConfig = {
  label: string
  preClassName?: string
}

const BareCodeContext = React.createContext<BareCodeConfig | null>(null)

const InsidePreContext = React.createContext(false)

function readCode(pre: HTMLPreElement | null | undefined) {
  return Promise.resolve(pre?.querySelector('code')?.textContent ?? pre?.textContent ?? '')
}

function selectCode(event: React.KeyboardEvent<HTMLDivElement>) {
  if (event.key.toLowerCase() !== 'a' || !(event.metaKey || event.ctrlKey) || event.altKey) return
  const code = event.currentTarget.querySelector('pre')
  if (!code) return
  event.preventDefault()
  window.getSelection()?.selectAllChildren(code)
}

type CodeBlockPreProps = React.ComponentProps<'pre'> & {
  'data-language'?: string
  label: string
}

function CodeBlockPre({ label, className, children, ...props }: CodeBlockPreProps) {
  const contextRef = React.use(CodeBlockPreContext)
  return (
    <ScrollArea className="min-w-0 rounded-[inherit] [[data-code-header]~&]:rounded-t-none">
      <ScrollAreaViewport
        role="group"
        aria-label={label}
        onKeyDown={selectCode}
        className="data-has-overflow-x:overscroll-x-contain"
      >
        <pre
          ref={contextRef}
          {...props}
          tabIndex={undefined}
          className={cn(
            'docs-code w-max min-w-full px-4 py-3 text-(--docs-syntax-plain)',
            '[&_span]:text-(--shiki-docs)',
            '[&>code]:block [&>code:has(>.line)]:grid',
            '[&_.line]:-mx-4 [&_.line]:min-h-lh [&_.line]:px-4',
            '[&_.highlighted]:bg-state-accent-active [&_.highlighted]:shadow-[inset_2px_0_0_var(--color-state-accent-solid)]',
            '[&_.highlighted-word]:rounded-sm [&_.highlighted-word]:bg-state-accent-hover [&_.highlighted-word]:px-0.5',
            className,
          )}
        >
          <InsidePreContext value>{children}</InsidePreContext>
        </pre>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar orientation="horizontal" className="px-2">
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}

function CodeBlockHeader({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      data-code-header=""
      className={cn(
        'flex h-10 items-center justify-between gap-2 border-b border-divider-subtle ps-4 pe-2',
        className,
      )}
      {...props}
    />
  )
}

type CodeBlockTitleProps = React.ComponentProps<'span'> & {
  language?: boolean
}

function CodeBlockTitle({ className, language = false, ...props }: CodeBlockTitleProps) {
  return (
    <span
      className={cn(
        'min-w-0 truncate text-text-tertiary',
        language ? 'docs-label normal-case' : 'docs-small',
        className,
      )}
      {...props}
    />
  )
}

function CodeBlockCopyButton({ className }: { className?: string }) {
  const preRef = React.use(CodeBlockPreContext)
  return (
    <CopyButton
      text={() => readCode(preRef?.current)}
      aria-label="Copy code"
      className={className}
    />
  )
}

type CodeBlockProps = Omit<CodeBlockPreProps, 'label'> & {
  title?: string
  'data-lines'?: number | string
}

function CodeBlock({ title, 'data-lines': _lines, ...props }: CodeBlockProps) {
  const preRef = React.useRef<HTMLPreElement>(null)
  const titleId = React.useId()
  const bare = React.use(BareCodeContext)
  if (bare !== null)
    return (
      <CodeBlockPre
        {...props}
        label={bare.label}
        className={cn('bg-transparent', bare.preClassName, props.className)}
      />
    )
  const language = props['data-language']
  const label = title ?? (language && !plainLanguages.has(language) ? language : undefined)
  return (
    <CodeBlockPreContext value={preRef}>
      <figure
        data-block=""
        aria-labelledby={label ? titleId : undefined}
        className="group/code relative min-w-0 rounded-xl border border-divider-regular bg-background-section"
      >
        {label ? (
          <CodeBlockHeader>
            <CodeBlockTitle id={titleId} language={title === undefined}>
              {label}
            </CodeBlockTitle>
            <CodeBlockCopyButton />
          </CodeBlockHeader>
        ) : (
          <CodeBlockCopyButton className="absolute inset-e-2.5 top-3 z-10 bg-background-default transition-opacity duration-150 hover:bg-background-default-hover active:bg-background-default-dimmed motion-reduce:transition-none pointer-fine:opacity-0 pointer-fine:group-focus-within/code:opacity-100 pointer-fine:group-hover/code:opacity-100 pointer-fine:data-copied:opacity-100 pointer-fine:data-popup-open:opacity-100" />
        )}
        <CodeBlockPre {...props} label={label ?? 'Code'} />
      </figure>
    </CodeBlockPreContext>
  )
}

export {
  BareCodeContext,
  CodeBlock,
  CodeBlockHeader,
  CodeBlockPre,
  CodeBlockTitle,
  InsidePreContext,
  readCode,
}
