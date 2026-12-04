import {
  DialogBackdrop,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import * as React from 'react'
import { SearchPanel } from './panel'

type SearchDialogContentProps = {
  inputRef: React.RefObject<HTMLInputElement | null>
  navigatedRef: React.RefObject<boolean>
  onClose: () => void
  onNavigate: (url: string) => void
}

function SearchDialogContent({
  inputRef,
  navigatedRef,
  onClose,
  onNavigate,
}: SearchDialogContentProps) {
  return (
    <DialogPortal>
      <DialogBackdrop />
      <DialogViewport className="flex items-start justify-center sm:px-4 sm:pt-[12dvh]">
        <DialogPopup
          initialFocus={inputRef}
          finalFocus={() => !navigatedRef.current}
          className="flex h-dvh w-full flex-col overflow-hidden bg-components-panel-bg outline-hidden transition-none sm:h-auto sm:max-h-[min(36rem,80dvh)] sm:max-w-160 sm:rounded-2xl sm:border-[0.5px] sm:border-components-panel-border sm:shadow-2xl"
        >
          <DialogTitle className="sr-only">Search documentation</DialogTitle>
          <SearchPanel inputRef={inputRef} onClose={onClose} onNavigate={onNavigate} />
        </DialogPopup>
      </DialogViewport>
    </DialogPortal>
  )
}

export { SearchDialogContent }
