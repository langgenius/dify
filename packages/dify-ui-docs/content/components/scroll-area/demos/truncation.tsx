import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'

const files = [
  'customer-support-playbook-2026-q3-final-reviewed.pdf',
  'pricing.md',
  'product-faq-with-troubleshooting-steps-for-self-hosted-deployments.docx',
  'refund-policy.txt',
  'api-reference-export-generated-from-openapi-schema.html',
  'onboarding-checklist.xlsx',
  'release-notes-archive-including-all-patch-versions.md',
  'security-whitepaper.pdf',
]

export function ScrollAreaTruncationDemo() {
  return (
    <ScrollArea className="h-48 w-full max-w-72 rounded-xl">
      <ScrollAreaViewport
        role="region"
        aria-label="Uploaded documents"
        className="border-[0.5px] border-components-panel-border bg-components-panel-bg"
      >
        <ScrollAreaContent style={{ minWidth: 0 }}>
          <ul className="flex flex-col gap-0.5 p-2">
            {files.map((file) => (
              <li
                key={file}
                className="flex h-8 min-w-0 items-center gap-2 rounded-lg px-2 text-text-secondary"
              >
                <span aria-hidden="true" className="i-ri-file-text-line size-4 shrink-0" />
                <span className="min-w-0 truncate system-sm-regular">{file}</span>
              </li>
            ))}
          </ul>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
