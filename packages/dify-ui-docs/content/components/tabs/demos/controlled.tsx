import { Button } from '@langgenius/dify-ui/button'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import * as React from 'react'

type Version = 'draft' | 'published'

export function TabsControlledDemo() {
  const [version, setVersion] = React.useState<Version>('draft')

  return (
    <div className="flex w-full max-w-96 flex-col items-start gap-3">
      <Tabs value={version} onValueChange={setVersion} className="w-full">
        <TabsList aria-label="Workflow versions" className="border-b border-divider-subtle">
          <TabsTab value="draft">Draft</TabsTab>
          <TabsTab value="published">Published</TabsTab>
          <TabsIndicator />
        </TabsList>
        <TabsPanel value="draft" className="py-3 system-sm-regular text-text-secondary">
          The draft has 2 unpublished changes.
        </TabsPanel>
        <TabsPanel value="published" className="py-3 system-sm-regular text-text-secondary">
          Version 14 is live for all users of this app.
        </TabsPanel>
      </Tabs>
      <Button size="small" variant="primary" onClick={() => setVersion('published')}>
        View published version
      </Button>
    </div>
  )
}
