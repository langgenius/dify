import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

export function CollapsibleHiddenUntilFoundDemo() {
  return (
    <Collapsible className="w-full max-w-80">
      <CollapsibleTrigger className="flex min-h-9 w-full touch-manipulation items-center gap-1.5 rounded-lg px-2 py-1.5 text-start system-sm-semibold text-text-secondary transition-colors select-none hover:bg-state-base-hover hover:text-text-primary active:bg-state-base-active data-panel-open:text-text-primary pointer-coarse:min-h-11">
        <span
          aria-hidden="true"
          className="i-ri-arrow-down-s-line size-4 shrink-0 -rotate-90 text-text-tertiary transition-transform duration-150 ease-out in-data-panel-open:rotate-0 motion-reduce:transition-none rtl:rotate-90 rtl:in-data-panel-open:rotate-0"
        />
        Supported file types
      </CollapsibleTrigger>
      <CollapsiblePanel hiddenUntilFound>
        <p className="ps-7.5 pe-2 pt-1 pb-2 system-sm-regular text-text-secondary">
          TXT, Markdown, PDF, HTML, EPUB, XLSX, DOCX, and CSV — up to 15 MB per file.
        </p>
      </CollapsiblePanel>
    </Collapsible>
  )
}
