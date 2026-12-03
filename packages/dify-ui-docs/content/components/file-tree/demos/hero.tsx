import type { FileTreeIconType } from '@langgenius/dify-ui/file-tree'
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

type PluginFile = { path: string; name: string; icon: FileTreeIconType }

const providerFiles: PluginFile[] = [
  { path: 'provider/weather.yaml', name: 'weather.yaml', icon: 'code' },
  { path: 'provider/weather.py', name: 'weather.py', icon: 'code' },
]

const toolFiles: PluginFile[] = [
  { path: 'tools/current_weather.yaml', name: 'current_weather.yaml', icon: 'code' },
  { path: 'tools/current_weather.py', name: 'current_weather.py', icon: 'code' },
  { path: 'tools/forecast.yaml', name: 'forecast.yaml', icon: 'code' },
  { path: 'tools/forecast.py', name: 'forecast.py', icon: 'code' },
]

const rootFiles: PluginFile[] = [
  { path: 'manifest.yaml', name: 'manifest.yaml', icon: 'code' },
  { path: 'main.py', name: 'main.py', icon: 'code' },
  { path: 'requirements.txt', name: 'requirements.txt', icon: 'text' },
  { path: 'README.md', name: 'README.md', icon: 'markdown' },
  { path: 'PRIVACY.md', name: 'PRIVACY.md', icon: 'markdown' },
]

export function FileTreeHeroDemo() {
  const [selectedPath, setSelectedPath] = React.useState('tools/forecast.yaml')

  const renderFile = ({ path, name, icon }: PluginFile) => (
    <FileTreeFile key={path} selected={selectedPath === path} onClick={() => setSelectedPath(path)}>
      <FileTreeIcon type={icon} />
      <FileTreeLabel>{name}</FileTreeLabel>
    </FileTreeFile>
  )

  return (
    <div className="flex w-full max-w-xl flex-col overflow-hidden rounded-xl border border-divider-subtle sm:flex-row">
      <FileTree
        aria-label="Weather plugin files"
        className="shrink-0 border-b border-divider-subtle bg-background-default-subtle sm:w-56 sm:border-e sm:border-b-0"
      >
        <FileTreeList>
          <FileTreeFolder>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>_assets</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>
              {renderFile({ path: '_assets/icon.svg', name: 'icon.svg', icon: 'image' })}
            </FileTreeFolderPanel>
          </FileTreeFolder>
          <FileTreeFolder>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>provider</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>{providerFiles.map(renderFile)}</FileTreeFolderPanel>
          </FileTreeFolder>
          <FileTreeFolder defaultOpen>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>tools</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>{toolFiles.map(renderFile)}</FileTreeFolderPanel>
          </FileTreeFolder>
          {rootFiles.map(renderFile)}
        </FileTreeList>
      </FileTree>
      <div className="flex min-w-0 flex-1 flex-col gap-1 bg-components-panel-bg p-4">
        <p className="system-xs-medium-uppercase text-text-tertiary">Preview</p>
        <p className="truncate font-mono system-sm-regular text-text-secondary">{selectedPath}</p>
      </div>
    </div>
  )
}
