import type { FileTreeIconType } from '@langgenius/dify-ui/file-tree'
import {
  FileTree,
  FileTreeBadge,
  FileTreeFile,
  FileTreeFolder,
  FileTreeFolderPanel,
  FileTreeFolderTrigger,
  FileTreeIcon,
  FileTreeLabel,
  FileTreeList,
  FileTreeMeta,
} from '@langgenius/dify-ui/file-tree'
import * as React from 'react'

type DocumentNode = {
  id: string
  name: string
  icon: FileTreeIconType
  meta?: string
  badge?: string
  children?: DocumentNode[]
}

const documents: DocumentNode[] = [
  {
    id: 'product',
    name: 'product-docs',
    icon: 'folder',
    children: [
      { id: 'getting-started', name: 'getting-started.md', icon: 'markdown' },
      { id: 'api-reference', name: 'api-reference.pdf', icon: 'pdf', badge: '12 MB' },
      {
        id: 'guides',
        name: 'guides',
        icon: 'folder',
        children: [
          { id: 'rag-pipeline', name: 'rag-pipeline.md', icon: 'markdown' },
          {
            id: 'agent-strategies',
            name: 'agent-strategies.md',
            icon: 'markdown',
            meta: 'indexing',
          },
        ],
      },
    ],
  },
  {
    id: 'support',
    name: 'support',
    icon: 'folder',
    children: [
      { id: 'faq', name: 'faq.csv', icon: 'table' },
      { id: 'pricing', name: 'pricing.xlsx', icon: 'table' },
    ],
  },
  { id: 'changelog', name: 'changelog.txt', icon: 'text' },
  { id: 'export', name: 'workspace-export.zip', icon: 'archive', badge: '48 MB' },
]

export function FileTreeDataDrivenDemo() {
  const [selectedId, setSelectedId] = React.useState('getting-started')

  const renderNodes = (nodes: DocumentNode[]) =>
    nodes.map((node) =>
      node.children ? (
        <FileTreeFolder key={node.id} defaultOpen={node.id !== 'support'}>
          <FileTreeFolderTrigger>
            <FileTreeIcon type={node.icon} />
            <FileTreeLabel>{node.name}</FileTreeLabel>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel>{renderNodes(node.children)}</FileTreeFolderPanel>
        </FileTreeFolder>
      ) : (
        <FileTreeFile
          key={node.id}
          selected={selectedId === node.id}
          onClick={() => setSelectedId(node.id)}
        >
          <FileTreeIcon type={node.icon} />
          <FileTreeLabel>{node.name}</FileTreeLabel>
          {node.meta && <FileTreeMeta>{node.meta}</FileTreeMeta>}
          {node.badge && <FileTreeBadge>{node.badge}</FileTreeBadge>}
        </FileTreeFile>
      ),
    )

  return (
    <FileTree
      aria-label="Product knowledge base documents"
      className="w-80 rounded-xl border border-divider-subtle bg-background-default-subtle"
    >
      <FileTreeList>{renderNodes(documents)}</FileTreeList>
    </FileTree>
  )
}
