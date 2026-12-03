import type { ComponentProps } from 'react'
import type { IHighlight } from 'react-pdf-highlighter'
import { useEffect, useRef } from 'react'
import {
  PdfHighlighter as ReactPdfHighlighter,
  PdfLoader as ReactPdfLoader,
} from 'react-pdf-highlighter'
import 'react-pdf-highlighter/dist/style.css'

type ReactPdfHighlighterProps<T_HT extends IHighlight> = ComponentProps<
  typeof ReactPdfHighlighter<T_HT>
>

type PdfHighlighterProps<T_HT extends IHighlight> = Omit<
  ReactPdfHighlighterProps<T_HT>,
  'pdfScaleValue'
> & {
  pdfScaleValue?: ReactPdfHighlighterProps<T_HT>['pdfScaleValue']
}

export function PdfHighlighter<T_HT extends IHighlight>({
  pdfScaleValue = 'auto',
  ...props
}: PdfHighlighterProps<T_HT>) {
  const highlighterRef = useRef<ReactPdfHighlighter<T_HT>>(null)

  useEffect(() => {
    const instance = highlighterRef.current
    return () => {
      if (!instance) return
      // react-pdf-highlighter schedules a 500ms debouncedScaleValue timer from ResizeObserver
      // without cancelling it on unmount; clearing viewer prevents it from scrolling a detached DOM tree.
      Object.assign(instance, { viewer: undefined })
    }
  }, [])

  return <ReactPdfHighlighter ref={highlighterRef} {...props} pdfScaleValue={pdfScaleValue} />
}

export function PdfLoader(props: ComponentProps<typeof ReactPdfLoader>) {
  return <ReactPdfLoader {...props} />
}
