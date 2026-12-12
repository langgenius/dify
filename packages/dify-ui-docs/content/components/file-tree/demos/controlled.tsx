import { Button } from '@langgenius/dify-ui/button'
import {
  FileTree,
  FileTreeFile,
  FileTreeFolder,
  FileTreeFolderPanel,
  FileTreeFolderTrigger,
  FileTreeIcon,
  FileTreeLabel,
  FileTreeList,
} from '@langgenius/dify-ui/file-tree'
import * as React from 'react'

const folders = [
  { name: 'nodes', files: ['llm.json', 'knowledge-retrieval.json', 'code.json'] },
  { name: 'variables', files: ['environment.json', 'conversation.json'] },
]

export function FileTreeControlledDemo() {
  const [openFolders, setOpenFolders] = React.useState<string[]>(['nodes'])
  const [selectedFile, setSelectedFile] = React.useState('nodes/llm.json')
  const allOpen = openFolders.length === folders.length
  const titleId = React.useId()

  return (
    <div className="flex w-full max-w-80 flex-col gap-1">
      <div className="flex items-center justify-between border-b border-divider-subtle ps-2 pb-1.5">
        <p id={titleId} className="m-0 system-xs-semibold-uppercase text-text-tertiary">
          Workflow files
        </p>
        <Button
          size="small"
          variant="ghost"
          onClick={() => setOpenFolders(allOpen ? [] : folders.map(({ name }) => name))}
        >
          {allOpen ? 'Collapse all' : 'Expand all'}
        </Button>
      </div>
      <FileTree aria-labelledby={titleId} className="p-0">
        <FileTreeList>
          {folders.map(({ name, files }) => (
            <FileTreeFolder
              key={name}
              open={openFolders.includes(name)}
              onOpenChange={(open) =>
                setOpenFolders((current) =>
                  open ? [...current, name] : current.filter((folder) => folder !== name),
                )
              }
            >
              <FileTreeFolderTrigger>
                <FileTreeIcon type="folder" />
                <FileTreeLabel>{name}</FileTreeLabel>
              </FileTreeFolderTrigger>
              <FileTreeFolderPanel>
                {files.map((file) => {
                  const path = `${name}/${file}`
                  return (
                    <FileTreeFile
                      key={path}
                      selected={selectedFile === path}
                      onClick={() => setSelectedFile(path)}
                    >
                      <FileTreeIcon type="json" />
                      <FileTreeLabel>{file}</FileTreeLabel>
                    </FileTreeFile>
                  )
                })}
              </FileTreeFolderPanel>
            </FileTreeFolder>
          ))}
          <FileTreeFile
            selected={selectedFile === 'workflow.yml'}
            onClick={() => setSelectedFile('workflow.yml')}
          >
            <FileTreeIcon type="code" />
            <FileTreeLabel>workflow.yml</FileTreeLabel>
          </FileTreeFile>
        </FileTreeList>
      </FileTree>
    </div>
  )
}
