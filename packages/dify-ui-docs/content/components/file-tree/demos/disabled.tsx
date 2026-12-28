import {
  FileTree,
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

export function FileTreeDisabledDemo() {
  const [selectedFile, setSelectedFile] = React.useState('package.json')

  return (
    <FileTree aria-label="Project files" className="w-full max-w-80">
      <FileTreeList>
        <FileTreeFolder disabled>
          <FileTreeFolderTrigger>
            <FileTreeIcon type="folder" />
            <FileTreeLabel>node_modules</FileTreeLabel>
            <FileTreeMeta>generated</FileTreeMeta>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel />
        </FileTreeFolder>
        <FileTreeFolder defaultOpen disabled>
          <FileTreeFolderTrigger>
            <FileTreeIcon type="folder" />
            <FileTreeLabel>dist</FileTreeLabel>
            <FileTreeMeta>read-only</FileTreeMeta>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel>
            <FileTreeFile
              selected={selectedFile === 'dist/index.js'}
              onClick={() => setSelectedFile('dist/index.js')}
            >
              <FileTreeIcon type="code" />
              <FileTreeLabel>index.js</FileTreeLabel>
            </FileTreeFile>
          </FileTreeFolderPanel>
        </FileTreeFolder>
        <FileTreeFile
          selected={selectedFile === 'package.json'}
          onClick={() => setSelectedFile('package.json')}
        >
          <FileTreeIcon type="json" />
          <FileTreeLabel>package.json</FileTreeLabel>
        </FileTreeFile>
        <FileTreeFile disabled>
          <FileTreeIcon type="file" />
          <FileTreeLabel>.env</FileTreeLabel>
          <FileTreeMeta>hidden</FileTreeMeta>
        </FileTreeFile>
      </FileTreeList>
    </FileTree>
  )
}
