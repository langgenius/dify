import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

export function CollapsibleHiddenUntilFoundDemo() {
  return (
    <Collapsible className="w-full max-w-80">
      <CollapsibleTrigger className="group flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2 text-start system-sm-semibold text-text-secondary transition-colors hover:bg-state-base-hover hover:text-text-primary active:bg-state-base-active data-panel-open:text-text-primary">
        Supported file types
        <span
          aria-hidden="true"
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-150 ease-out group-data-panel-open:rotate-90 motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100 [&:dir(rtl)]:group-data-panel-open:-rotate-90"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel hiddenUntilFound>
        <p className="px-2 pt-1 pb-2 system-sm-regular text-text-secondary">
          TXT, Markdown, PDF, HTML, EPUB, XLSX, DOCX, and CSV — up to 15 MB per file.
        </p>
      </CollapsiblePanel>
    </Collapsible>
  )
}
