'use client'
import type { EditorProps } from '@monaco-editor/react'
import dynamic from '@/next/dynamic'
import { MonacoEditorSkeleton } from './monaco-editor-skeleton'

const LazyMonacoEditor = dynamic<EditorProps>(() => import('./monaco-editor'), {
  ssr: false,
  loading: () => <MonacoEditorSkeleton />,
})

export default LazyMonacoEditor
