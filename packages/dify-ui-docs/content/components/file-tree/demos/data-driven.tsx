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
    id: 'travel',
    name: 'Travel',
    icon: 'folder',
    children: [
      { id: 'itinerary', name: 'itinerary.pdf', icon: 'pdf', badge: '2.1 MB' },
      { id: 'packing-list', name: 'packing-list.md', icon: 'markdown' },
      {
        id: 'photos',
        name: 'Photos',
        icon: 'folder',
        children: [
          { id: 'sunrise', name: 'sunrise.jpg', icon: 'image' },
          { id: 'harbor', name: 'harbor.jpg', icon: 'image', meta: 'uploading' },
        ],
      },
    ],
  },
  {
    id: 'finance',
    name: 'Finance',
    icon: 'folder',
    children: [
      { id: 'budget', name: 'budget-2026.xlsx', icon: 'table' },
      { id: 'receipts', name: 'receipts.csv', icon: 'table' },
    ],
  },
  { id: 'notes', name: 'notes.txt', icon: 'text' },
  { id: 'backup', name: 'phone-backup.zip', icon: 'archive', badge: '48 MB' },
]

export function FileTreeDataDrivenDemo() {
  const [selectedId, setSelectedId] = React.useState('itinerary')

  const renderNodes = (nodes: DocumentNode[]) =>
    nodes.map((node) =>
      node.children ? (
        <FileTreeFolder key={node.id} defaultOpen={node.id !== 'finance'}>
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
    <FileTree aria-label="My documents" className="w-full max-w-80">
      <FileTreeList>{renderNodes(documents)}</FileTreeList>
    </FileTree>
  )
}
