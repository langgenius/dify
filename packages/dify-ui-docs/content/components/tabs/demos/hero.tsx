import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'

const stats = [
  { label: 'Conversations', value: '1,284' },
  { label: 'Avg. response', value: '1.8 s' },
  { label: 'Satisfaction', value: '92%' },
]

const conversations = [
  { title: 'Refund for an annual plan', time: '2 min ago' },
  { title: 'Change the billing email', time: '18 min ago' },
]

export function TabsHeroDemo() {
  return (
    <Tabs defaultValue="overview" className="w-full max-w-96">
      <TabsList aria-label="App sections" className="border-b border-divider-subtle">
        <TabsTab value="overview">Overview</TabsTab>
        <TabsTab value="logs">Logs</TabsTab>
        <TabsTab value="annotations">Annotations</TabsTab>
        <TabsIndicator />
      </TabsList>
      <TabsPanel value="overview" className="mt-1 rounded-lg px-2 py-3.5">
        <dl className="grid grid-cols-3 gap-3">
          {stats.map((stat) => (
            <div key={stat.label} className="flex min-w-0 flex-col gap-1">
              <dt className="truncate system-xs-regular text-text-tertiary">{stat.label}</dt>
              <dd className="system-xl-semibold text-text-primary tabular-nums">{stat.value}</dd>
            </div>
          ))}
        </dl>
      </TabsPanel>
      <TabsPanel value="logs" className="mt-1 rounded-lg px-2 py-1.5">
        <ul className="flex flex-col">
          {conversations.map((conversation) => (
            <li
              key={conversation.title}
              className="flex items-center justify-between gap-3 py-2 system-sm-regular"
            >
              <span className="truncate text-text-secondary">{conversation.title}</span>
              <span className="shrink-0 system-xs-regular text-text-tertiary">
                {conversation.time}
              </span>
            </li>
          ))}
        </ul>
      </TabsPanel>
      <TabsPanel value="annotations" className="mt-1 flex flex-col gap-1 rounded-lg px-2 py-3.5">
        <p className="system-xl-semibold text-text-primary tabular-nums">38 replies</p>
        <p className="system-xs-regular text-text-tertiary">
          Answer matching questions without calling the model.
        </p>
      </TabsPanel>
    </Tabs>
  )
}
