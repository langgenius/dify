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

type PluginFile = {
  path: string
  name: string
  icon: FileTreeIconType
  meta: string
  preview: string
}

const providerFiles: PluginFile[] = [
  {
    path: 'provider/weather.yaml',
    name: 'weather.yaml',
    icon: 'code',
    meta: 'YAML · 6 lines',
    preview: `identity:
  author: langgenius
  name: weather
credentials_for_provider:
  api_key:
    type: secret-input`,
  },
  {
    path: 'provider/weather.py',
    name: 'weather.py',
    icon: 'code',
    meta: 'Python · 5 lines',
    preview: `class WeatherProvider(ToolProvider):
    def _validate_credentials(self, credentials):
        if not credentials.get("api_key"):
            raise ToolProviderCredentialValidationError("Missing key")`,
  },
]

const toolFiles: PluginFile[] = [
  {
    path: 'tools/current_weather.yaml',
    name: 'current_weather.yaml',
    icon: 'code',
    meta: 'YAML · 7 lines',
    preview: `identity:
  name: current_weather
parameters:
  - name: city
    type: string
    required: true
    form: llm`,
  },
  {
    path: 'tools/current_weather.py',
    name: 'current_weather.py',
    icon: 'code',
    meta: 'Python · 5 lines',
    preview: `class CurrentWeatherTool(Tool):
    def _invoke(self, tool_parameters):
        city = tool_parameters["city"]
        return self.create_json_message(fetch_current(city))`,
  },
  {
    path: 'tools/forecast.yaml',
    name: 'forecast.yaml',
    icon: 'code',
    meta: 'YAML · 8 lines',
    preview: `identity:
  name: forecast
parameters:
  - name: city
    type: string
    required: true
  - name: days
    type: number`,
  },
  {
    path: 'tools/forecast.py',
    name: 'forecast.py',
    icon: 'code',
    meta: 'Python · 5 lines',
    preview: `class ForecastTool(Tool):
    def _invoke(self, tool_parameters):
        days = int(tool_parameters.get("days", 3))
        return self.create_json_message(fetch_forecast(days))`,
  },
]

const assetFile: PluginFile = {
  path: '_assets/icon.svg',
  name: 'icon.svg',
  icon: 'image',
  meta: 'SVG · 412 B',
  preview: `<svg viewBox="0 0 24 24" fill="none">
  <circle cx="12" cy="12" r="5" />
  <path d="M12 2v3m0 14v3M2 12h3m14 0h3" />
</svg>`,
}

const rootFiles: PluginFile[] = [
  {
    path: 'manifest.yaml',
    name: 'manifest.yaml',
    icon: 'code',
    meta: 'YAML · 6 lines',
    preview: `version: 0.4.2
type: plugin
author: langgenius
name: weather
plugins:
  tools: [provider/weather.yaml]`,
  },
  {
    path: 'main.py',
    name: 'main.py',
    icon: 'code',
    meta: 'Python · 4 lines',
    preview: `from dify_plugin import Plugin, DifyPluginEnv

plugin = Plugin(DifyPluginEnv())
plugin.run()`,
  },
  {
    path: 'requirements.txt',
    name: 'requirements.txt',
    icon: 'text',
    meta: 'Text · 2 lines',
    preview: `dify_plugin>=0.2.0,<0.3.0
httpx>=0.27.0`,
  },
  {
    path: 'README.md',
    name: 'README.md',
    icon: 'markdown',
    meta: 'Markdown · 4 lines',
    preview: `# Weather plugin

Fetch live weather conditions and multi-day
forecasts inside Dify workflows and agents.`,
  },
  {
    path: 'PRIVACY.md',
    name: 'PRIVACY.md',
    icon: 'markdown',
    meta: 'Markdown · 3 lines',
    preview: `# Privacy policy

City names are forwarded to the configured
weather API and are not stored by the plugin.`,
  },
]

const filesByPath = new Map(
  [assetFile, ...providerFiles, ...toolFiles, ...rootFiles].map((file) => [file.path, file]),
)

export function FileTreeHeroDemo() {
  const [selectedPath, setSelectedPath] = React.useState('tools/forecast.yaml')
  const selectedFile = filesByPath.get(selectedPath)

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
        className="shrink-0 border-b border-divider-subtle bg-background-default-subtle sm:w-52 sm:border-e sm:border-b-0"
      >
        <FileTreeList>
          <FileTreeFolder>
            <FileTreeFolderTrigger>
              <FileTreeIcon type="folder" />
              <FileTreeLabel>_assets</FileTreeLabel>
            </FileTreeFolderTrigger>
            <FileTreeFolderPanel>{renderFile(assetFile)}</FileTreeFolderPanel>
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
