'use client'

import type { ReactElement } from 'react'
import { noop } from 'es-toolkit/function'
import {
  PdfHighlighter,
  PdfLoader,
} from '@/app/components/base/file-uploader/pdf-highlighter-adapter'
import { useObjectUrl } from '@/hooks/use-object-url'
import { basePath } from '@/utils/var'

export function AgentFilePdfPreview({
  data,
  failure,
  loading,
  url,
}: {
  data?: Blob
  failure: ReactElement
  loading: ReactElement
  url?: string
}) {
  const objectUrl = useObjectUrl(url ? undefined : data)
  const pdfUrl = url ?? objectUrl

  return (
    <div className="relative flex min-h-40 flex-1 flex-col">
      {pdfUrl ? (
        <PdfLoader
          key={pdfUrl}
          workerSrc={`${basePath}/pdf.worker.min.mjs`}
          url={pdfUrl}
          beforeLoad={loading}
          errorMessage={failure}
        >
          {(pdfDocument) => (
            <PdfHighlighter
              pdfDocument={pdfDocument}
              pdfScaleValue="page-width"
              enableAreaSelection={() => false}
              scrollRef={noop}
              onScrollChange={noop}
              onSelectionFinished={() => null}
              highlightTransform={() => <div />}
              highlights={[]}
            />
          )}
        </PdfLoader>
      ) : (
        loading
      )}
    </div>
  )
}
