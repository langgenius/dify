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
  const [selectedFile, setSelectedFile] = React.useState('manifest.yaml')

  return (
    <FileTree aria-label="Installed plugin files" className="w-full max-w-80">
      <FileTreeList>
        <FileTreeFolder disabled>
          <FileTreeFolderTrigger>
            <FileTreeIcon type="folder" />
            <FileTreeLabel>.venv</FileTreeLabel>
            <FileTreeMeta>generated</FileTreeMeta>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel />
        </FileTreeFolder>
        <FileTreeFolder defaultOpen disabled>
          <FileTreeFolderTrigger>
            <FileTreeIcon type="folder" />
            <FileTreeLabel>schemas</FileTreeLabel>
            <FileTreeMeta>locked open</FileTreeMeta>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel>
            <FileTreeFile
              selected={selectedFile === 'schemas/input.json'}
              onClick={() => setSelectedFile('schemas/input.json')}
            >
              <FileTreeIcon type="json" />
              <FileTreeLabel>input.json</FileTreeLabel>
            </FileTreeFile>
          </FileTreeFolderPanel>
        </FileTreeFolder>
        <FileTreeFile
          selected={selectedFile === 'manifest.yaml'}
          onClick={() => setSelectedFile('manifest.yaml')}
        >
          <FileTreeIcon type="code" />
          <FileTreeLabel>manifest.yaml</FileTreeLabel>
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
