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

type ProjectFile = {
  path: string
  name: string
  icon: FileTreeIconType
  meta: string
  preview: string
}

const publicFiles: ProjectFile[] = [
  {
    path: 'public/favicon.svg',
    name: 'favicon.svg',
    icon: 'image',
    meta: 'SVG · 4 lines',
    preview: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor">
  <circle cx="12" cy="12" r="9" />
  <path d="M12 7v5l3 2" />
</svg>`,
  },
]

const sourceFiles: ProjectFile[] = [
  {
    path: 'src/main.ts',
    name: 'main.ts',
    icon: 'code',
    meta: 'TypeScript · 12 lines',
    preview: `import cities from './cities.json'
import { formatTime } from './clock'
import './styles.css'

const app = document.querySelector('#app')!

setInterval(() => {
  const rows = cities.map((city) =>
    \`\${city.name}  \${formatTime(city.zone)}\`,
  )
  app.textContent = rows.join('\\n')
}, 1000)`,
  },
  {
    path: 'src/clock.ts',
    name: 'clock.ts',
    icon: 'code',
    meta: 'TypeScript · 9 lines',
    preview: `export function formatTime(
  zone: string,
  now = new Date(),
) {
  return now.toLocaleTimeString(undefined, {
    timeStyle: 'short',
    timeZone: zone,
  })
}`,
  },
  {
    path: 'src/cities.json',
    name: 'cities.json',
    icon: 'json',
    meta: 'JSON · 5 lines',
    preview: `[
  { "name": "Lisbon", "zone": "Europe/Lisbon" },
  { "name": "Seoul", "zone": "Asia/Seoul" },
  { "name": "Lima", "zone": "America/Lima" }
]`,
  },
  {
    path: 'src/styles.css',
    name: 'styles.css',
    icon: 'code',
    meta: 'CSS · 4 lines',
    preview: `#app {
  white-space: pre;
  font-variant-numeric: tabular-nums;
}`,
  },
]

const rootFiles: ProjectFile[] = [
  {
    path: 'index.html',
    name: 'index.html',
    icon: 'code',
    meta: 'HTML · 6 lines',
    preview: `<!doctype html>
<html lang="en">
  <title>World clock</title>
  <div id="app"></div>
  <script type="module" src="/src/main.ts"></script>
</html>`,
  },
  {
    path: 'package.json',
    name: 'package.json',
    icon: 'json',
    meta: 'JSON · 7 lines',
    preview: `{
  "name": "world-clock",
  "private": true,
  "scripts": {
    "dev": "vite"
  }
}`,
  },
  {
    path: 'README.md',
    name: 'README.md',
    icon: 'markdown',
    meta: 'Markdown · 3 lines',
    preview: `# World clock

The local time in a few cities around the world.`,
  },
]

const filesByPath = new Map(
  [...publicFiles, ...sourceFiles, ...rootFiles].map((file) => [file.path, file]),
)

export function FileTreeHeroDemo() {
  const [selectedPath, setSelectedPath] = React.useState('src/clock.ts')
  const selectedFile = filesByPath.get(selectedPath)

  const renderFile = ({ path, name, icon }: ProjectFile) => (
    <FileTreeFile key={path} selected={selectedPath === path} onClick={() => setSelectedPath(path)}>
      <FileTreeIcon type={icon} />
      <FileTreeLabel>{name}</FileTreeLabel>
    </FileTreeFile>
  )

  return (
    <div className="flex w-full max-w-xl flex-col overflow-hidden rounded-xl border border-divider-subtle sm:flex-row">
      <FileTree
        aria-label="World clock project files"
        className="shrink-0 border-b border-divider-subtle bg-background-default-subtle sm:w-52 sm:border-e sm:border-b-0"
      >
        <FileTreeList>
          <FileTreeFolder>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>public</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>{publicFiles.map(renderFile)}</FileTreeFolderPanel>
          </FileTreeFolder>
          <FileTreeFolder defaultOpen>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>src</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>{sourceFiles.map(renderFile)}</FileTreeFolderPanel>
          </FileTreeFolder>
          {rootFiles.map(renderFile)}
        </FileTreeList>
      </FileTree>
      <div className="flex min-w-0 flex-1 flex-col bg-background-default">
        <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-4 py-2.5">
          <span className="truncate font-mono system-xs-medium text-text-primary">
            {selectedFile?.path}
          </span>
          <span className="shrink-0 system-xs-regular text-text-tertiary">
            {selectedFile?.meta}
          </span>
        </div>
        <pre className="m-0 flex-1 overflow-x-auto p-4 code-xs-regular text-text-secondary">
          <code>{selectedFile?.preview}</code>
        </pre>
      </div>
    </div>
  )
}
