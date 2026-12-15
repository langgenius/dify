## Tasks

- [x] Gate Console detail, preview and mutations without changing list queries; preserve authorized export, deletion and workspace tag management. Verify ordinary Apps, Roster Agents, foreign tenants, hidden runtime Apps and tag binding edits in `services/app/test_console_service.py`, `controllers/common/rbac/test_locators.py` and `repositories/test_tag_repository.py`.
- [x] Recheck direct and delegated execution. Verify stale ORM rows, pinned Agent snapshots, materialized Workflow Tools and External Agent sends in `services/test_app_generate_service.py`, `core/workflow/nodes/agent_v2/test_binding_resolver.py`, `core/workflow/test_workflow_tool_container_handler.py` and `repositories/external_agents/test_runtime_repository.py`.
- [x] Filter Webhook, Plugin and Schedule targets before dispatch; recheck queued and paused work. Verify mixed subscribers, charges, terminal redelivery and restoration in `controllers/trigger/test_webhook.py`, `tasks/test_trigger_processing_tasks.py`, `services/trigger/test_schedule_runtime.py`, `tasks/test_async_workflow_tasks.py` and `tasks/app_generate/test_workflow_execute_task.py`.
- [x] Verify the dedicated WebApp disablement response, old credentials, closed entry points and native Service API, OpenAPI and MCP errors in their controller tests. Validate the behavior delta with `openspec validate enforce-disabled-app-access --strict`.

Test paths above are relative to `api/tests/unit_tests/`.
