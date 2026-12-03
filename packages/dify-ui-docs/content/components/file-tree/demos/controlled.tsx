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
  const allOpen = openFolders.length === folders.length
  const titleId = React.useId()

  return (
    <div className="flex w-80 flex-col rounded-xl border border-divider-subtle bg-background-default-subtle">
      <div className="flex items-center justify-between border-b border-divider-subtle py-1 ps-3 pe-1">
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
      <FileTree aria-labelledby={titleId}>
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
                {files.map((file) => (
                  <FileTreeFile key={file}>
                    <FileTreeIcon type="json" />
                    <FileTreeLabel>{file}</FileTreeLabel>
                  </FileTreeFile>
                ))}
              </FileTreeFolderPanel>
            </FileTreeFolder>
          ))}
          <FileTreeFile>
            <FileTreeIcon type="code" />
            <FileTreeLabel>workflow.yml</FileTreeLabel>
          </FileTreeFile>
        </FileTreeList>
      </FileTree>
    </div>
  )
}
