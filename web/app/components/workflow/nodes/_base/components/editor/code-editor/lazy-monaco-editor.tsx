'use client'
import type { EditorProps } from '@monaco-editor/react'
import { lazy, Suspense } from 'react'
import { MonacoEditorSkeleton } from './monaco-editor-skeleton'

const MonacoEditor = lazy(() => import('./monaco-editor'))

function LazyMonacoEditor(props: EditorProps) {
  return (
    <Suspense fallback={<MonacoEditorSkeleton isEmpty={!props.value} />}>
      <MonacoEditor {...props} />
    </Suspense>
  )
}

export default LazyMonacoEditor
