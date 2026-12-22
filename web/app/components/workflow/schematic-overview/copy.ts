export type SchematicCopy = {
  modalTitle: string
  modalSubtitle: string
  rootBreadcrumb: string
  backToParent: string
  directionHorizontal: string
  directionVertical: string
  fitView: string
  zoomIn: string
  zoomOut: string
  resetZoom: string
  close: string
  emptyTitle: string
  emptyDescription: string
  emptyContainerDescription: string
  nodesCount: (count: number) => string
  edgesCount: (count: number) => string
  containersCount: (count: number) => string
  childNodesBadge: (count: number) => string
  enterContainer: string
  hoverContainerHint: string
  clickContainerHint: string
  locateOnCanvas: string
  doubleClickHint: string
  disconnectedSection: string
  upstreamLabel: (count: number) => string
  downstreamLabel: (count: number) => string
  elseDetail: string
  failureLabel: string
  timeoutLabel: string
  conditionUnset: string
  containerPreviewTitle: string
  iterationLabel: string
  loopLabel: string
  pathLegend: string
  selectedNodeHint: string
}

const zhCopy: SchematicCopy = {
  modalTitle: '流程结构总览',
  modalSubtitle: '统一尺寸 · 网格对齐 · 清晰表达节点关系与分支流向',
  rootBreadcrumb: '主流程',
  backToParent: '返回上一级',
  directionHorizontal: '横向排布',
  directionVertical: '纵向排布',
  fitView: '适应视图',
  zoomIn: '放大',
  zoomOut: '缩小',
  resetZoom: '重置为 100%',
  close: '关闭总览',
  emptyTitle: '当前画布暂无可展示节点',
  emptyDescription: '在工作流画布中添加节点后，可在此查看整洁的网格结构图。',
  emptyContainerDescription: '该容器内暂无子节点。',
  nodesCount: (count) => `${count} 节点`,
  edgesCount: (count) => `${count} 连线`,
  containersCount: (count) => `${count} 容器`,
  childNodesBadge: (count) => `${count} 节点`,
  enterContainer: '查看内部流程',
  hoverContainerHint: '容器内部预览',
  clickContainerHint: '点击进入容器查看完整内部网格',
  locateOnCanvas: '在画布中定位',
  doubleClickHint: '双击节点可定位至主画布',
  disconnectedSection: '未连接节点',
  upstreamLabel: (count) => `上游 ${count}`,
  downstreamLabel: (count) => `下游 ${count}`,
  elseDetail: '不满足以上条件时执行',
  failureLabel: '异常分支',
  timeoutLabel: '超时',
  conditionUnset: '未设置条件',
  containerPreviewTitle: '容器内部流程',
  iterationLabel: '迭代',
  loopLabel: '循环',
  pathLegend: '悬浮节点高亮链路 · 悬浮连线查看条件 · 点击容器展开内部',
  selectedNodeHint: '已选中节点',
}

const enCopy: SchematicCopy = {
  modalTitle: 'Workflow Schematic Overview',
  modalSubtitle: 'Uniform cards · Grid-aligned layout · Clear flow and branch conditions',
  rootBreadcrumb: 'Main Flow',
  backToParent: 'Back',
  directionHorizontal: 'Horizontal',
  directionVertical: 'Vertical',
  fitView: 'Fit to view',
  zoomIn: 'Zoom in',
  zoomOut: 'Zoom out',
  resetZoom: 'Reset to 100%',
  close: 'Close overview',
  emptyTitle: 'No workflow nodes to display',
  emptyDescription: 'Add nodes on the canvas to inspect their structured schematic flow here.',
  emptyContainerDescription: 'This container has no child nodes yet.',
  nodesCount: (count) => `${count} ${count === 1 ? 'node' : 'nodes'}`,
  edgesCount: (count) => `${count} ${count === 1 ? 'edge' : 'edges'}`,
  containersCount: (count) => `${count} ${count === 1 ? 'container' : 'containers'}`,
  childNodesBadge: (count) => `${count} ${count === 1 ? 'node' : 'nodes'}`,
  enterContainer: 'Inspect container',
  hoverContainerHint: 'Inner flow preview',
  clickContainerHint: 'Click container to drill into inner flow',
  locateOnCanvas: 'Locate on canvas',
  doubleClickHint: 'Double-click a node to jump to it on the canvas',
  disconnectedSection: 'Unconnected nodes',
  upstreamLabel: (count) => `${count} upstream`,
  downstreamLabel: (count) => `${count} downstream`,
  elseDetail: 'Runs when none of the above conditions match',
  failureLabel: 'On Failure',
  timeoutLabel: 'Timeout',
  conditionUnset: 'Condition not set',
  containerPreviewTitle: 'Container Inner Flow',
  iterationLabel: 'Iteration',
  loopLabel: 'Loop',
  pathLegend: 'Hover node for path · Hover edge for condition · Click container to open',
  selectedNodeHint: 'Selected node',
}

export function getSchematicCopy(language?: string): SchematicCopy {
  if (language?.toLowerCase().startsWith('zh')) return zhCopy
  return enCopy
}
