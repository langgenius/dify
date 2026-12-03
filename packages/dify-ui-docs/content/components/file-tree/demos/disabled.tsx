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

export function FileTreeDisabledDemo() {
  return (
    <FileTree
      aria-label="Installed plugin files"
      className="w-80 rounded-xl border border-divider-subtle bg-background-default-subtle"
    >
      <FileTreeList>
        <FileTreeFolder disabled>
          <FileTreeFolderTrigger>
            <FileTreeIcon type="folder" />
            <FileTreeLabel>.venv</FileTreeLabel>
            <FileTreeMeta>generated</FileTreeMeta>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel />
        </FileTreeFolder>
        <FileTreeFile>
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
