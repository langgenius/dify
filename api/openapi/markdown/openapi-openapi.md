# OpenAPI
User-scoped programmatic API (bearer auth). A stream operation called with the header X-Dify-Stream-Result: job runs as a background job and answers JSON with the job's state instead of the stream; X-Dify-Job-Wait-Seconds sets how long it waits for a result and Idempotency-Key makes a repeated call return the first job. Without the header it streams.

## Version: 1.0

### Available authorizations
#### Bearer (HTTP, bearer)
Use the Service API key as a Bearer token in the Authorization header.
Bearer format: API_KEY

---
## openapi
User-scoped operations

### [GET] /_catalog
Machine-readable catalog of every op on this surface

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Success |  |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /_health
#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Health check | **application/json**: [HealthResponse](#healthresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /_version
#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Server version | **application/json**: [ServerVersionResponse](#serverversionresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /account
**Return account details with workspace visibility bounded by PAT scope**

The account snapshot supplies current memberships and the default workspace.
A PAT's admitted workspace IDs narrow that snapshot; the returned default is
present only when its workspace remains visible. Non-PAT requests have no
workspace filter. This handler is read-only and does not change membership.

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Account info | **application/json**: [AccountResponse](#accountresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /account/sessions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 100 |
| page | query |  | No | integer, <br>**Default:** 1 |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Session list | **application/json**: [SessionListResponse](#sessionlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /account/sessions/self
#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Session revoked | **application/json**: [RevokeResponse](#revokeresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /account/sessions/{session_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| session_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Session revoked | **application/json**: [RevokeResponse](#revokeresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| mode | query | Only list apps of this type | No | string, <br>**Available values:** "advanced-chat", "agent-chat", "chat", "completion", "workflow" |
| name | query | Filter by a name substring; an app id returns that one app and ignores `mode` | No | string |
| page | query |  | No | integer, <br>**Default:** 1 |
| workspace_id | query | Only the apps of this workspace; leave it out to list the apps of every workspace | No | string (uuid) |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App list | **application/json**: [AppListResponse](#applistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /apps/{app_id}
**Delete the app**

Answers 404 when the app does not exist in the workspace, 403 when the
caller is not allowed to delete it, and 409 while it is deployed to an
environment (Enterprise).

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| fields | query |  | No | string |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App description | **application/json**: [AppDescribeResponse](#appdescriberesponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/advanced-chat:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [AdvancedChatRunPayload](#advancedchatrunpayload)<br>**multipart/form-data**: [AdvancedChatRunPayload](#advancedchatrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent description | **application/json**: [RosterAgentDescribeResponse](#rosteragentdescriberesponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/agent/package
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The folder as a zip | **application/json**: [BinaryFileResponse](#binaryfileresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/agent/package:check
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [AppFolderPayload](#appfolderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Check result | **application/json**: [AppPackageCheckResponse](#apppackagecheckresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/agent/package:import
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [AppFolderPayload](#appfolderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The check, and whether the folder was saved | **application/json**: [AppPackageImportResponse](#apppackageimportresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/agent/skills
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Skills | **application/json**: [RosterAgentSkillsResponse](#rosteragentskillsresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/agent/skills
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [RosterAgentSkillsPayload](#rosteragentskillspayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Skills | **application/json**: [RosterAgentSkillsResponse](#rosteragentskillsresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/agent/versions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Versions | **application/json**: [RosterAgentVersionListResponse](#rosteragentversionlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/agent/versions/{version_id}:restore
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| version_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Restored into the draft | **application/json**: [RestoredRosterAgentResponse](#restoredrosteragentresponse)<br> |
| 403 | Forbidden | **application/json**: [PaidPlanRequiredError](#paidplanrequirederror)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/agent:publish
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [PublishRosterAgentPayload](#publishrosteragentpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Published | **application/json**: [PublishRosterAgentResponse](#publishrosteragentresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/agent:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [ChatRunPayload](#chatrunpayload)<br>**multipart/form-data**: [ChatRunPayload](#chatrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/api-keys
**List the app's API keys**

Every key is returned with its full token. Answers 404 when the app does
not exist in the workspace or the token cannot reach it.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | API keys | **application/json**: [AppApiKeyListResponse](#appapikeylistresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/api-keys
**Create an API key for the app**

The full token is returned only in this response; store it securely.
Answers 400 when the app has reached its API key limit and 409 when the
app is an agent app that has not been published.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | API key created | **application/json**: [AppApiKeyRow](#appapikeyrow)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /apps/{app_id}/api-keys/{api_key_id}
**Delete an API key of the app**

Answers 404 when `api_key_id` is not a valid id or names no key of this app.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| api_key_id | path |  | Yes | string |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | API key deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/advanced-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/advanced-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatAppInfoPatch](#chatappinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AgentAppInfo](#agentappinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AgentAppInfoPatch](#agentappinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AgentAppInfo](#agentappinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/agent-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/agent-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatAppInfoPatch](#chatappinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatAppInfoPatch](#chatappinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [ChatAppInfo](#chatappinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/completion
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AppSettingsInfo](#appsettingsinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/completion
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppInfoPatch](#appinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AppSettingsInfo](#appsettingsinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/app-info/workflow
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AppSettingsInfo](#appsettingsinfo)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/app-info/workflow
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppInfoPatch](#appinfopatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | App info | **application/json**: [AppSettingsInfo](#appsettingsinfo)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/chat:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [ChatRunPayload](#chatrunpayload)<br>**multipart/form-data**: [ChatRunPayload](#chatrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/completion:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [CompletionRunPayload](#completionrunpayload)<br>**multipart/form-data**: [CompletionRunPayload](#completionrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/dependencies:check
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Dependencies checked | **application/json**: [CheckDependenciesResponse](#checkdependenciesresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/draft/advanced-chat/nodes/{node_id}:run
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| node_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [AdvancedChatNodeRunPayload](#advancedchatnoderunpayload)<br>**multipart/form-data**: [AdvancedChatNodeRunPayload](#advancedchatnoderunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Node execution | **application/json**: [WorkflowRunNodeExecutionResponse](#workflowrunnodeexecutionresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/draft/advanced-chat:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [ChatRunPayload](#chatrunpayload)<br>**multipart/form-data**: [ChatRunPayload](#chatrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/draft/agent:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [ChatRunPayload](#chatrunpayload)<br>**multipart/form-data**: [ChatRunPayload](#chatrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/draft/workflow/nodes/{node_id}:run
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| node_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [NodeRunPayload](#noderunpayload)<br>**multipart/form-data**: [NodeRunPayload](#noderunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Node execution | **application/json**: [WorkflowRunNodeExecutionResponse](#workflowrunnodeexecutionresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/draft/workflow:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [DraftWorkflowRunPayload](#draftworkflowrunpayload)<br>**multipart/form-data**: [DraftWorkflowRunPayload](#draftworkflowrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/dsl
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| include_secret | query | Include secret values in plaintext in the exported DSL | No | boolean |
| workflow_id | query | Export a specific workflow version instead of the current draft | No | string (uuid) |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Export successful | **application/json**: [AppDslExportResponse](#appdslexportresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/env
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Environment variables | **application/json**: [EnvVariableListResponse](#envvariablelistresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /apps/{app_id}/env/{env_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| env_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Variable removed | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/env/{env_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| env_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [EnvVariableSetPayload](#envvariablesetpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Variable set | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/files
Upload a file to use as an input variable when running the app

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [FileUploadPayload](#fileuploadpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | File uploaded successfully | **application/json**: [FileResponse](#fileresponse)<br> |
| 400 | Bad request — invalid filename or blocked extension | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Unauthorized — invalid or expired bearer token | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | File too large | **application/json**: [ErrorBody](#errorbody)<br> |
| 415 | Unsupported file type | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/human-input-forms/{form_token}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| form_token | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Form definition | **application/json**: [HumanInputFormDefinitionResponse](#humaninputformdefinitionresponse)<br> |
| 409 | Conflict | **application/json**: [AlreadySubmittedError](#alreadysubmittederror)<br>[ErrorBody](#errorbody)<br> |
| 410 | Gone | **application/json**: [ExpiredError](#expirederror)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/human-input-forms/{form_token}:submit
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| form_token | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [OpenApiFormSubmitPayload](#openapiformsubmitpayload)<br>**multipart/form-data**: [OpenApiFormSubmitPayload](#openapiformsubmitpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Form submitted | **application/json**: [FormSubmitResponse](#formsubmitresponse)<br> |
| 400 | Bad Request | **application/json**: [InvalidInputError](#invalidinputerror)<br>[ErrorBody](#errorbody)<br> |
| 409 | Conflict | **application/json**: [AlreadySubmittedError](#alreadysubmittederror)<br>[WorkflowNotActiveError](#workflownotactiveerror)<br>[ErrorBody](#errorbody)<br> |
| 410 | Gone | **application/json**: [ExpiredError](#expirederror)<br>[ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/jobs/{job_id}:stop
**Stop a job of the caller**

Precondition: the guards admitted the caller for the app.
Postcondition: a job that is not final is asked to stop and its state is returned; 404 job_not_found when
the job is missing, expired or not the caller's for this app.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| job_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Job state | **application/json**: [JobState](#jobstate)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/jobs/{job_id}:wait
**Wait for a job of the caller**

Precondition: the guards admitted the caller for the app.
Postcondition: the job's state with hints after waiting up to query.wait_seconds; 404 job_not_found when the
job is missing, expired or not the caller's for this app.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| wait_seconds | query | How long to wait for a final state, at most 10 seconds; 0 looks once and answers without waiting | No | integer, <br>**Default:** 10 |
| app_id | path |  | Yes | string |
| job_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Job state | **application/json**: [JobState](#jobstate)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/mcp-server
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | MCP server | **application/json**: [AppMcpServerResponse](#appmcpserverresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/mcp-server
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppMcpServerPatch](#appmcpserverpatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | MCP server | **application/json**: [AppMcpServerResponse](#appmcpserverresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/nodes/{node_id}/credential
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| node_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [StepCredentialPayload](#stepcredentialpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The step's account | **application/json**: [StepAccountResponse](#stepaccountresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/nodes/{node_id}/subscription
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| node_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [StepSubscriptionPayload](#stepsubscriptionpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The step's subscription | **application/json**: [StepAccountResponse](#stepaccountresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/package
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The folder as a zip | **application/json**: [BinaryFileResponse](#binaryfileresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/package:check
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [AppFolderPayload](#appfolderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Check result | **application/json**: [AppPackageCheckResponse](#apppackagecheckresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/package:import
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [AppFolderPayload](#appfolderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | The check, and whether the folder was saved | **application/json**: [AppPackageImportResponse](#apppackageimportresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/release:check
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Release check | **application/json**: [ReleaseCheckResponse](#releasecheckresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/runs
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| last_id | query | Cursor: id of the last run on the previous page | No | string (uuid) |
| limit | query |  | No | integer, <br>**Default:** 20 |
| status | query |  | No | string, <br>**Available values:** "failed", "partial-succeeded", "running", "stopped", "succeeded" |
| triggered_from | query | debugging: draft test runs, as in the console; app-run: real use by people and other systems; webhook, schedule and plugin: runs a trigger of the published app started | No | string, <br>**Available values:** "app-run", "debugging", "plugin", "schedule", "webhook", <br>**Default:** debugging |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run list | **application/json**: [RunListResponse](#runlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/runs/{run_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| run_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run detail | **application/json**: [WorkflowRunDetailResponse](#workflowrundetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/runs/{run_id}/events
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| continue_on_pause | query | Whether to keep the event stream open on pause | No | boolean |
| include_state_snapshot | query | Whether to include workflow state snapshots | No | boolean |
| app_id | path |  | Yes | string |
| run_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | SSE event stream | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/runs/{run_id}/nodes
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| run_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Node steps | **application/json**: [WorkflowRunNodeExecutionListResponse](#workflowrunnodeexecutionlistresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/runs/{run_id}:stop
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| run_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run stopped | **application/json**: [TaskStopResponse](#taskstopresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/service-api
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Service API | **application/json**: [ServiceApi](#serviceapi)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/service-api
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ServiceApiPatch](#serviceapipatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Service API | **application/json**: [ServiceApi](#serviceapi)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/service-api/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Service API | **application/json**: [AgentServiceApi](#agentserviceapi)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/service-api/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ServiceApiPatch](#serviceapipatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Service API | **application/json**: [AgentServiceApi](#agentserviceapi)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/tasks/{task_id}:stop
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| task_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Task stopped | **application/json**: [TaskStopResponse](#taskstopresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/tracing
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tracing | **application/json**: [AppTracing](#apptracing)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/tracing
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppTracingPatch](#apptracingpatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tracing | **application/json**: [AppTracing](#apptracing)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/tracing/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tracing | **application/json**: [AppTracing](#apptracing)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/tracing/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppTracingPatch](#apptracingpatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tracing | **application/json**: [AppTracing](#apptracing)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/triggers
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Triggers | **application/json**: [AppTriggerListResponse](#apptriggerlistresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/triggers/{trigger_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| trigger_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppTriggerPatch](#apptriggerpatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger | **application/json**: [AppTriggerRow](#apptriggerrow)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/versions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| named_only | query | Only versions that have a name | No | boolean |
| page | query |  | No | integer, <br>**Default:** 1 |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Version list | **application/json**: [VersionListResponse](#versionlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/versions/{version_id}:restore
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| version_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Restored into the draft | **application/json**: [RestoreResponse](#restoreresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp-access
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web-app access | **application/json**: [WebAppAccess](#webappaccess)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/webapp-access
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WebAppAccessPayload](#webappaccesspayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web-app access | **application/json**: [WebAppAccessResult](#webappaccessresult)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp-access/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web-app access | **application/json**: [WebAppAccess](#webappaccess)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /apps/{app_id}/webapp-access/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WebAppAccessPayload](#webappaccesspayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web-app access | **application/json**: [WebAppAccessResult](#webappaccessresult)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/advanced-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [AdvancedChatWebApp](#advancedchatwebapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/advanced-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AdvancedChatWebAppPatch](#advancedchatwebapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [AdvancedChatWebApp](#advancedchatwebapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [AgentWebApp](#agentwebapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/agent
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatWebAppPatch](#chatwebapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [AgentWebApp](#agentwebapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/agent-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [ChatWebApp](#chatwebapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/agent-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatWebAppPatch](#chatwebapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [ChatWebApp](#chatwebapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/webapp/agent:reset
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | New URL token | **application/json**: [WebAppToken](#webapptoken)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [ChatWebApp](#chatwebapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ChatWebAppPatch](#chatwebapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [ChatWebApp](#chatwebapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/completion
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [WebApp](#webapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/completion
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WebAppPatch](#webapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [WebApp](#webapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webapp/workflow
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [WorkflowWebApp](#workflowwebapp)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /apps/{app_id}/webapp/workflow
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WorkflowWebAppPatch](#workflowwebapppatch)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Web app | **application/json**: [WorkflowWebApp](#workflowwebapp)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/webapp:reset
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | New URL token | **application/json**: [WebAppToken](#webapptoken)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /apps/{app_id}/webhooks/{node_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |
| node_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Webhook | **application/json**: [AppWebhookResponse](#appwebhookresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}/workflow:run
**Run the app and hand back its frames**

Precondition: the route's guards admitted the caller for the app.
Postcondition: the run's SSE frames with the route's hint layers, after the run was accepted and audited;
the service's errors are raised as HTTP errors and nothing is audited.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [WorkflowRunPayload](#workflowrunpayload)<br>**multipart/form-data**: [WorkflowRunPayload](#workflowrunpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Run result (SSE stream); with X-Dify-Stream-Result: job, the job's state (JobState) | **application/json**: [EventStreamResponse](#eventstreamresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /apps/{app_id}:publish
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| app_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [PublishPayload](#publishpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Published | **application/json**: [PublishResponse](#publishresponse)<br> |
| 403 | Forbidden | **application/json**: [PaidPlanRequiredError](#paidplanrequirederror)<br>[ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /mcp
**Serve one MCP JSON-RPC message**

Precondition: a POST to the openapi blueprint. Postcondition: 404, as for an unknown path, before
anything else when ``OPENAPI_MCP_ENABLED`` is false. Otherwise 200 with a JSON-RPC reply
(result, or error for an unsupported tool name); 400 with a JSON-RPC INVALID_REQUEST error, before the
message is parsed, when the ``MCP-Protocol-Version`` header names a version this server does not support
(``initialize`` is exempt; no header means 2025-03-26; the error's ``id`` is null when the message has none);
202 with no body for a notification or an unparsable message that has no ``id``; 400 with a JSON-RPC error
for any other unparsable message; 413 with a JSON-RPC error when the body is above
``MCP_MAX_BODY_BYTES`` and sent with a ``Content-Length`` (checked before the body is read and
before any login check); a body above the cap sent without a ``Content-Length`` (chunked) is
cut at the cap and answers 400 with a JSON-RPC parse error; 403 with a JSON-RPC error, before the body is
read, when an ``Origin`` header is present and is neither this server's own nor in
``OPENAPI_CORS_ALLOW_ORIGINS`` (no ``Origin``: unchanged). A missing or invalid bearer, on
``initialize``, ``tools/list`` or the op a ``tools/call`` runs, answers 401 with a challenge
that points to this server's sign-in. A sign-in that lacks the access the op of a ``tools/call`` needs
answers the op's 403 with its challenge, so the client can sign in again for that access; an op's other
403 is a tool error. Otherwise ``initialize`` and ``tools/list`` answer as any
request on this surface does, with its error body and headers: 429 with Retry-After above the
per-token limit, 403 for a broken licence, 503 when bearer login is off. ``ping``, notifications,
``dify_find`` and ``dify_skill`` have no login check.

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Success |  |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /node-types
#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Node types | **application/json**: [NodeTypeListResponse](#nodetypelistresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /node-types/{node_type}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| node_type | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Node type | **application/json**: [NodeTypeDetailResponse](#nodetypedetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /oauth/device/approve
#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DeviceMutateRequest](#devicemutaterequest)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Approved | **application/json**: [DeviceMutateResponse](#devicemutateresponse)<br> |
| 404 | Unknown or expired user code | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| 409 | Already resolved, in progress, or state lost | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| 503 | Approval outcome unknown | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /oauth/device/code
#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DeviceCodeRequest](#devicecoderequest)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Device code created | **application/json**: [DeviceCodeResponse](#devicecoderesponse)<br> |
| 400 | Unsupported client | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /oauth/device/deny
#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DeviceMutateRequest](#devicemutaterequest)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Denied | **application/json**: [DeviceMutateResponse](#devicemutateresponse)<br> |
| 404 | Unknown or expired user code | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| 409 | Already resolved, in progress, or state lost | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| 503 | Approval outcome unknown | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /oauth/device/lookup
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| user_code | query |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Device lookup result | **application/json**: [DeviceLookupResponse](#devicelookupresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /oauth/device/token
#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DevicePollRequest](#devicepollrequest)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Device token | **application/json**: [DeviceTokenResponse](#devicetokenresponse)<br> |
| 400 | Authorization pending, polling too fast, expired, denied, or superseded by a later approval | **application/json**: [DeviceFlowErrorResponse](#deviceflowerrorresponse)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workspace list | **application/json**: [WorkspaceListResponse](#workspacelistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workspace detail | **application/json**: [WorkspaceDetailResponse](#workspacedetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/agents
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| name | query | Filter by a name substring | No | string |
| page | query |  | No | integer, <br>**Default:** 1 |
| published | query | true lists the Agents that have a published version, false the ones that have none yet | No | boolean |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent list | **application/json**: [RosterAgentListResponse](#rosteragentlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/agents
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [CreateRosterAgentPayload](#createrosteragentpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Created | **application/json**: [CreatedRosterAgentResponse](#createdrosteragentresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/api-tool-providers
**List the workspace's API tool providers, one page at a time**

Every entry carries the provider name, icon, description, labels, and
the names of the tools its schema defines — never credential values.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | API tool providers | **application/json**: [ApiToolProviderListResponse](#apitoolproviderlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/api-tool-providers
**Add an API tool provider**

`schema` is an OpenAPI schema of `schema_type` that defines the
provider's tools; `credentials` configures how calls authenticate.
Answers 400 for a duplicate name, an invalid schema, or invalid
credentials. The response masks credential values.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ApiToolProviderPayload](#apitoolproviderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Provider created | **application/json**: [ApiToolProviderResponse](#apitoolproviderresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/api-tool-providers/{provider_name}
**Delete an API tool provider**

Apps that used the provider's tools lose them; the credential is gone
for good. Answers 404 when `provider_name` names no provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_name | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Provider deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/api-tool-providers/{provider_name}
**Read one API tool provider**

`credentials` echoes back with secret values masked. Answers 404 when
`provider_name` names no provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_name | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | API tool provider | **application/json**: [ApiToolProviderResponse](#apitoolproviderresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /workspaces/{workspace_id}/api-tool-providers/{provider_name}
**Replace an API tool provider**

Full replace: the stored icon, schema, credentials, disclaimer, and
labels become the request's. A body `name` different from
`provider_name` renames the provider. Answers 404 when `provider_name`
names no provider and 400 for invalid input.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_name | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ApiToolProviderPayload](#apitoolproviderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Provider replaced | **application/json**: [ApiToolProviderResponse](#apitoolproviderresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/apps/advanced-chat
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [CreateAppPayload](#createapppayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Created | **application/json**: [CreatedAppResponse](#createdappresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/apps/imports
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [AppDslImportPayload](#appdslimportpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Import completed | **application/json**: [AppDslImportResponse](#appdslimportresponse)<br> |
| 202 | Import pending confirmation | **application/json**: [AppDslImportResponse](#appdslimportresponse)<br> |
| 400 | Import failed | **application/json**: [AppDslImportResponse](#appdslimportresponse)<br>[ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/apps/imports/{import_id}:confirm
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| import_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Import confirmed | **application/json**: [Import](#import)<br> |
| 400 | Import failed | **application/json**: [Import](#import)<br>[ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/apps/imports:check
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DslCheckPayload](#dslcheckpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Check result | **application/json**: [DslCheckResponse](#dslcheckresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/apps/workflow
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [CreateAppPayload](#createapppayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Created | **application/json**: [CreatedAppResponse](#createdappresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/datasets
**List the workspace's knowledge bases, optionally filtered by name**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| for_workflow | query | Add each row's `node_data`, for a workflow's knowledge step | No | boolean |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| query | query | Words to match in the knowledge base name | No | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Knowledge bases | **application/json**: [DatasetListResponse](#datasetlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/datasets
**Create an empty knowledge base**

`provider=external` binds an external
knowledge API instead of indexing documents locally.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DatasetCreatePayload](#datasetcreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Knowledge base created | **application/json**: [DatasetResponse](#datasetresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/datasets/{dataset_id}
**Delete a knowledge base and its documents**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Knowledge base deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/datasets/{dataset_id}
**Read one knowledge base by id**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Knowledge base | **application/json**: [DatasetDetailResponse](#datasetdetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/datasets/{dataset_id}
**Update a knowledge base**

Only the fields present in the body change.

Indexing settings are fixed after creation; changing them rebuilds the
whole index and is not exposed here.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DatasetUpdatePayload](#datasetupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Knowledge base updated | **application/json**: [DatasetDetailResponse](#datasetdetailresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/datasets/{dataset_id}/document-batches/{batch}
**Aggregate indexing status for a batch: `error` if any document failed,**

`available` once all complete, even if some are disabled or archived.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| batch | path |  | Yes | string |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Indexing statuses | **application/json**: [DocumentIndexingStatusResponse](#documentindexingstatusresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/datasets/{dataset_id}/documents
**List the documents of a knowledge base**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| query | query | Words to match in the document name | No | string |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Documents | **application/json**: [DocumentListResponse](#documentlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/datasets/{dataset_id}/documents/{document_id}
**Delete a document from the knowledge base**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| document_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Document deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/datasets/{dataset_id}/documents/{document_id}
**Read one document, including its indexing status**

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| document_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Document | **application/json**: [DocumentResponse](#documentresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/datasets/{dataset_id}/documents/{document_id}:updateByText
**Replace a document's content and re-index it**

Poll the document by ID
to track indexing; its original import batch does not track this update.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| document_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DocumentUpdateByTextPayload](#documentupdatebytextpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Document updated | **application/json**: [DocumentUpdateResponse](#documentupdateresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/datasets/{dataset_id}/documents:createByText
**Create a document from raw text**

Indexing runs asynchronously; track
it with the document's `display_status` or the batch indexing-status op.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| dataset_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DocumentCreateByTextPayload](#documentcreatebytextpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Document created | **application/json**: [DocumentAndBatchResponse](#documentandbatchresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/default-models/{model_type}
**Read the workspace's default model of one model type**

`provider` and `model` are null while no default is set. An unknown
`model_type` answers 422.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| model_type | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Default model | **application/json**: [DefaultModelResponse](#defaultmodelresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /workspaces/{workspace_id}/default-models/{model_type}
**Set the workspace's default model of one model type**

An unknown `model_type` answers 422.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| model_type | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [DefaultModelPayload](#defaultmodelpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Default model set | **application/json**: [DefaultModelResponse](#defaultmodelresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-bases
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| query | query | Words to match in the knowledge base name | No | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Knowledge bases | **application/json**: [KnowledgeBaseListResponse](#knowledgebaselistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:cat
**Read Agent Knowledge Base entry content (cat)**

Reads a bounded text portion of one entry, equivalent to difyctl fs cat. Content follows stable source order. When next_page_token is present, reuse it with the same path and consistency_class. total is not returned because this response is a bounded content stream, not a collection. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| page_size | query | Maximum source segments to read (1-100); ignored when the selected entry has one bounded content value. | No | integer, <br>**Default:** 100 |
| page_token | query | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No | string |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry content | **application/json**: [KnowledgeFSEntryReadContentResponse](#knowledgefsentryreadcontentresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:diff
**Compare two Agent Knowledge Base entries (diff)**

Performs a side-effect-free comparison, equivalent to difyctl fs diff. POST is used because this is a structured query and an optional semantic summary can consume model quota. Automatic retries are not safe when include_semantic_summary=true because each retry can consume quota again. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [KnowledgeFSEntryComparePayload](#knowledgefsentrycomparepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry comparison | **application/json**: [KnowledgeFSEntryComparisonResponse](#knowledgefsentrycomparisonresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:find
**Find Agent Knowledge Base entries (find)**

Searches entries beneath path by name, resource type, or an exact metadata key/value pair, equivalent to difyctl fs find. Results use the canonical, stable Agent Knowledge Base traversal order. The opaque next_page_token captures that order; reuse it with unchanged filters and consistency_class. total is intentionally omitted because tenant-aware visibility scans are bounded and an exact count can require an unbounded scan. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| metadata_key | query | Exact metadata key; metadata_value must be supplied with it. | No | string |
| metadata_value | query | Exact metadata value; metadata_key must be supplied with it. | No | string |
| name_contains | query |  | No | string |
| page_size | query | Maximum number of results to return (1-100). | No | integer, <br>**Default:** 20 |
| page_token | query | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No | string |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |
| resource_type | query |  | No | string, <br>**Available values:** "artifact", "document", "evidence", "node", "source", "workspace" |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry search results | **application/json**: [KnowledgeFSEntryListResponse](#knowledgefsentrylistresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:grep
**Search Agent Knowledge Base content (grep)**

Searches readable content beneath path, equivalent to difyctl fs grep. Matches follow canonical entry traversal order and source-offset order within each entry. Results use the canonical, stable Agent Knowledge Base traversal order. The opaque next_page_token captures that order; reuse it with unchanged filters and consistency_class. total is intentionally omitted because tenant-aware visibility scans are bounded and an exact count can require an unbounded scan. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| page_size | query | Maximum number of results to return (1-100). | No | integer, <br>**Default:** 20 |
| page_token | query | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No | string |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |
| text | query | Text to find in readable entry content. | Yes | string |
| timeout_ms | query | Optional search time budget in milliseconds (1-10000). | No | integer |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base content matches | **application/json**: [KnowledgeFSEntryContentSearchResponse](#knowledgefsentrycontentsearchresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:ls
**List an Agent Knowledge Base directory (ls)**

Lists direct child entries under path, equivalent to difyctl fs ls. Results use the canonical, stable Agent Knowledge Base traversal order. The opaque next_page_token captures that order; reuse it with unchanged filters and consistency_class. total is intentionally omitted because tenant-aware visibility scans are bounded and an exact count can require an unbounded scan. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| page_size | query | Maximum number of results to return (1-100). | No | integer, <br>**Default:** 20 |
| page_token | query | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No | string |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry page | **application/json**: [KnowledgeFSEntryListResponse](#knowledgefsentrylistresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:stat
**Inspect an Agent Knowledge Base entry (stat)**

Returns stable metadata for one entry selected by canonical virtual path without reading content, equivalent to difyctl fs stat. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry metadata | **application/json**: [KnowledgeFSEntryMetadataResponse](#knowledgefsentrymetadataresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/knowledge-fs/knowledge-spaces/{knowledge_space_id}/fs:tree
**Traverse an Agent Knowledge Base directory (tree)**

Returns a depth- and page-size-bounded tree rooted at path, equivalent to difyctl fs tree. Results use the canonical, stable Agent Knowledge Base traversal order. The opaque next_page_token captures that order; reuse it with unchanged filters and consistency_class. total is intentionally omitted because tenant-aware visibility scans are bounded and an exact count can require an unbounded scan. Requires an account bearer with WORKSPACE_READ: an OAuth bearer, or a personal access token whose scope includes the workspace. Authentication and workspace scope are checked before request validation, and Agent Knowledge Base membership is revalidated for every call. A hidden or missing Agent Knowledge Base or entry uses the same 404 response. A workspace or Agent Knowledge Base whose managers turned agent access off answers 403. These operations are read-only and do not emit mutation audit events.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| knowledge_space_id | path | Stable Dify Agent Knowledge Base resource ID; treat it as opaque. | Yes | string |
| workspace_id | path | Dify workspace ID that owns the Agent Knowledge Base. | Yes | string |
| consistency_class | query | Optional Agent Knowledge Base read-consistency policy. | No | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |
| depth | query | Maximum tree depth (1-8). | No | integer |
| page_size | query | Maximum number of results to return (1-100). | No | integer, <br>**Default:** 20 |
| page_token | query | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No | string |
| path | query | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Agent Knowledge Base entry tree | **application/json**: [KnowledgeFSEntryTreeResponse](#knowledgefsentrytreeresponse)<br> |
| 400 | Invalid Agent Knowledge Base request | **application/json**: [ErrorBody](#errorbody)<br> |
| 401 | Missing or invalid account bearer | **application/json**: [ErrorBody](#errorbody)<br> |
| 403 | Caller lacks workspace or Agent Knowledge Base read access, or agent access is turned off | **application/json**: [ErrorBody](#errorbody)<br> |
| 404 | Agent Knowledge Base or entry is missing or hidden | **application/json**: [ErrorBody](#errorbody)<br> |
| 409 | Requested consistency conflicts with current state | **application/json**: [ErrorBody](#errorbody)<br> |
| 413 | Request exceeds an Agent Knowledge Base operational bound | **application/json**: [ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| 503 | Agent Knowledge Base is temporarily unavailable | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/marketplace/plugins
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| category | query | Only plugins of this category | No | string, <br>**Available values:** "agent-strategy", "datasource", "extension", "model", "tool", "trigger" |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| query | query | Words to search for; empty lists the most installed plugins | No | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Marketplace plugins | **application/json**: [MarketplacePluginListResponse](#marketplacepluginlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/mcp-providers
**Add an MCP provider**

The provider is saved with user-identity forwarding off, then the API
makes a best-effort connection to fetch the server's tools; a server
that cannot be reached yet still answers 201, just without tools.
Answers 400 for an invalid URL or a duplicate name, identifier, or
server URL.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [McpProviderPayload](#mcpproviderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Provider created | **application/json**: [McpProviderResponse](#mcpproviderresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/mcp-providers/{provider_id}
**Delete an MCP provider**

Apps that used the provider's tools lose them. Answers 404 when
`provider_id` names no provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Provider deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/mcp-providers/{provider_id}
**Read one MCP provider**

`server_url`, headers, and `authentication` echo back masked.
`is_team_authorization` is true once the workspace authorized the
provider through OAuth, which this API does not drive. Answers 404
when `provider_id` names no provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | MCP provider | **application/json**: [McpProviderResponse](#mcpproviderresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /workspaces/{workspace_id}/mcp-providers/{provider_id}
**Replace an MCP provider**

The request's URL is validated against the server before anything is
stored; the provider keeps its existing identity-forwarding mode.
A header sent back masked keeps its saved value, unless the URL
changes: then every header must be entered again.
Answers 404 when `provider_id` names no provider and 400 for an
invalid URL, a masked header sent with a new URL, or a conflicting
name, identifier, or server URL.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [McpProviderPayload](#mcpproviderpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Provider updated | **application/json**: [McpProviderResponse](#mcpproviderresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/mcp-providers/{provider_id}:refresh
**Fetch the provider's tools again from its server**

Reconnects to the stored server URL and replaces the cached tool
list; the response reports the result. Answers 404 when `provider_id`
names no provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Provider refreshed | **application/json**: [McpProviderResponse](#mcpproviderresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/members
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Member list | **application/json**: [MemberListResponse](#memberlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/members
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [MemberInvitePayload](#memberinvitepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Member invited | **application/json**: [MemberInviteResponse](#memberinviteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/members/{member_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| member_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Member removed | **application/json**: [MemberActionResponse](#memberactionresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/members/{member_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| member_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [MemberRoleUpdatePayload](#memberroleupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Role updated | **application/json**: [MemberActionResponse](#memberactionresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/model-providers/{provider}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Model provider | **application/json**: [ModelProviderDetailResponse](#modelproviderdetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/model-providers/{provider}/credentials
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ProviderCredentialCreatePayload](#providercredentialcreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Credential saved | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/model-providers/{provider}/credentials/{credential_id}
**Delete a saved model provider credential**

Answers 404 when `credential_id` is not among the credentials that
`describe.model_provider` lists for this provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/model-providers/{provider}/credentials/{credential_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ProviderCredentialUpdatePayload](#providercredentialupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential replaced | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/model-providers/{provider}/credentials/{credential_id}:activate
**Make a saved model provider credential the active one**

Answers 404 when `credential_id` is not among the credentials that
`describe.model_provider` lists for this provider.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential activated | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/model-providers/{provider}/models
**Delete a custom model, keeping its saved credentials**

`model` and `model_type` are required query parameters. Answers 404
when the provider's `custom_models` list has no entry with that model
and type. To remove the credentials too, delete them with
`delete.model.credential`: deleting the last one also removes the model.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| model | query | Model name, as in get.model | Yes | string |
| model_type | query | Enum class for model type. | Yes | string, <br>**Available values:** "llm", "moderation", "rerank", "speech2text", "text-embedding", "tts" |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Model deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/model-providers/{provider}/models/credentials
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ModelCredentialCreatePayload](#modelcredentialcreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Credential saved | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/model-providers/{provider}/models/credentials/{credential_id}
**Delete a saved credential of one model**

`model` and `model_type` are required query parameters. Answers 404
when `credential_id` is not among the credentials this model lists.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| model | query | Model name, as in get.model | Yes | string |
| model_type | query | Enum class for model type. | Yes | string, <br>**Available values:** "llm", "moderation", "rerank", "speech2text", "text-embedding", "tts" |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/model-providers/{provider}/models/credentials/{credential_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ModelCredentialUpdatePayload](#modelcredentialupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential replaced | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/model-providers/{provider}/models/credentials/{credential_id}:activate
**Make a saved credential the active one for one model**

Answers 404 when `credential_id` is not among the credentials this
model lists.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ModelRef](#modelref)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential activated | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/model-providers/{provider}/models/settings
**Read a model's enabled flag and load-balancing entries**

`enabled` is false while the model is disabled for this workspace.
Load-balancing entries carry credential ids, never credential values;
the entry with `inherit` true reuses the active credential.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| config_from | query | predefined-model: entries point at provider credentials; custom-model: at the model's own | Yes | string, <br>**Available values:** "custom-model", "predefined-model" |
| model | query | Model name, as in get.model | Yes | string |
| model_type | query | Enum class for model type. | Yes | string, <br>**Available values:** "llm", "moderation", "rerank", "speech2text", "text-embedding", "tts" |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Model settings | **application/json**: [ModelSettingsResponse](#modelsettingsresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /workspaces/{workspace_id}/model-providers/{provider}/models/settings
**Replace a model's enabled flag and load-balancing entries**

The list is declarative: load-balancing entries the workspace has but
the request omits are deleted. An entry with a null `credential_id`
reuses the active credential; at most one such entry is allowed, and
duplicate credential ids answer 422. Load-balancing entries always
reference saved credentials — inline credential values are not
accepted.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ModelSettingsPutPayload](#modelsettingsputpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Model settings | **application/json**: [ModelSettingsResponse](#modelsettingsresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/models
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| model_type | query | Only models of this type | No | string, <br>**Available values:** "llm", "moderation", "rerank", "speech2text", "text-embedding", "tts" |
| page | query |  | No | integer, <br>**Default:** 1 |
| provider | query | Only this provider's models, such as langgenius/openai/openai | No | string |
| query | query | Words to match in the model name, label or provider | No | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Models | **application/json**: [ModelListResponse](#modellistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/plugin-tasks/{task_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| task_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Install task | **application/json**: [PluginTaskResponse](#plugintaskresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/plugins
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| category | query | Only plugins of this category | No | string, <br>**Available values:** "agent-strategy", "datasource", "extension", "model", "tool", "trigger" |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Installed plugins | **application/json**: [PluginListResponse](#pluginlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/plugins/{plugin_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| plugin_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Plugin uninstalled | **application/json**: [PluginDeleteResponse](#plugindeleteresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/plugins:install
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [PluginInstallPayload](#plugininstallpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Install started | **application/json**: [PluginTaskStartResponse](#plugintaskstartresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/plugins:install-github
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [PluginGithubPayload](#plugingithubpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Install started | **application/json**: [PluginTaskStartResponse](#plugintaskstartresponse)<br> |
| 403 | Forbidden | **application/json**: [PaidPlanRequiredError](#paidplanrequirederror)<br>[PluginInstallForbiddenError](#plugininstallforbiddenerror)<br>[ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/plugins:install-package
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **multipart/form-data**: [PluginPackagePayload](#pluginpackagepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Install started | **application/json**: [PluginTaskStartResponse](#plugintaskstartresponse)<br> |
| 403 | Forbidden | **application/json**: [PaidPlanRequiredError](#paidplanrequirederror)<br>[PluginInstallForbiddenError](#plugininstallforbiddenerror)<br>[ErrorBody](#errorbody)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/skills
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| keyword | query | Words to match in the name, display name or description | No | string |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| tag | query | Only skills with every one of these tags; repeat to give several | No | [ string ] |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Skills | **application/json**: [SkillListResponse](#skilllistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/skills/imports
**Import an admitted editor's validated folder, returning a count of file entries only**

Creates a draft (201) or overwrites it (200), relaying archive and service errors.
Import never publishes. ``draft_hash`` is the draft's ``updated_at`` in whole seconds,
so an edit made in the same second as the export is not detected.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
| Yes | **application/json**: [SkillImportPayload](#skillimportpayload)<br>**multipart/form-data**: [SkillImportPayload](#skillimportpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Overwritten | **application/json**: [SkillImportResponse](#skillimportresponse)<br> |
| 201 | Created | **application/json**: [SkillImportResponse](#skillimportresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/skills/{skill_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| skill_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Skill | **application/json**: [SkillDescribeResponse](#skilldescriberesponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/skills/{skill_id}/archive
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| version_id | query | Export this published version instead of the draft | No | string (uuid) |
| skill_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Zip archive | **application/json**: [BinaryFileResponse](#binaryfileresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/skills/{skill_id}/versions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| skill_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Versions | **application/json**: [SkillVersionListResponse](#skillversionlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/skills/{skill_id}:publish
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| skill_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [SkillPublishPayload](#skillpublishpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Published | **application/json**: [SkillPublishResponse](#skillpublishresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/tool-providers/{provider}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tool provider | **application/json**: [ToolProviderDetailResponse](#toolproviderdetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/tool-providers/{provider}/credentials
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ToolCredentialCreatePayload](#toolcredentialcreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Credential saved | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/tool-providers/{provider}/credentials/{credential_id}
**Delete a saved tool provider credential**

Answers 404 when `credential_id` is not among the provider's saved
credentials in this workspace.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/tool-providers/{provider}/credentials/{credential_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| credential_id | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [ToolCredentialUpdatePayload](#toolcredentialupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Credential replaced | **application/json**: [CredentialWriteResponse](#credentialwriteresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/tool-providers/{provider}/tools/{name}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| name | path |  | Yes | string |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tool | **application/json**: [ToolDetailResponse](#tooldetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/tools
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| brief | query | Only names, a one-line description and whether each is ready; describe.tool gives the rest | No | boolean |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| provider | query | Only this provider's tools; its id, or its short name such as tavily | No | string |
| provider_type | query | Only tools of this provider type | No | string, <br>**Available values:** "api", "builtin", "mcp", "workflow" |
| query | query | Words to match in the tool name or label, or the provider id or label | No | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Tools | **application/json**: [ToolListResponse](#toollistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/trigger-providers
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger providers | **application/json**: [TriggerProviderListResponse](#triggerproviderlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/trigger-providers/{provider}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger provider | **application/json**: [TriggerProviderDetailResponse](#triggerproviderdetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/trigger-providers/{provider}/api-key-subscriptions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [TriggerApiKeySubscriptionCreatePayload](#triggerapikeysubscriptioncreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Trigger subscription created | **application/json**: [TriggerSubscriptionRow](#triggersubscriptionrow)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/trigger-providers/{provider}/subscriptions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| limit | query |  | No | integer, <br>**Default:** 20 |
| page | query |  | No | integer, <br>**Default:** 1 |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger subscriptions | **application/json**: [TriggerSubscriptionListResponse](#triggersubscriptionlistresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/trigger-providers/{provider}/subscriptions
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [TriggerSubscriptionCreatePayload](#triggersubscriptioncreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Trigger subscription created | **application/json**: [TriggerSubscriptionRow](#triggersubscriptionrow)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/trigger-providers/{provider}/subscriptions/{subscription_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| subscription_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger subscription deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/trigger-providers/{provider}/subscriptions/{subscription_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| subscription_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger subscription | **application/json**: [TriggerSubscriptionRow](#triggersubscriptionrow)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PATCH] /workspaces/{workspace_id}/trigger-providers/{provider}/subscriptions/{subscription_id}
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| provider | path |  | Yes | string |
| subscription_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [TriggerSubscriptionUpdatePayload](#triggersubscriptionupdatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Trigger subscription updated | **application/json**: [TriggerSubscriptionRow](#triggersubscriptionrow)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}/workflow-tools
**Publish a workflow app as a tool**

`workflow_app_id` names a workflow app whose published workflow backs
the tool. Answers 400 for a duplicate name or app id, an unknown app,
or an app without a published workflow.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WorkflowToolCreatePayload](#workflowtoolcreatepayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 201 | Workflow tool created | **application/json**: [WorkflowToolResponse](#workflowtoolresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [DELETE] /workspaces/{workspace_id}/workflow-tools/{workflow_tool_id}
**Unpublish a workflow tool**

Apps that used the tool lose it; the workflow app itself is
untouched. Answers 404 when `workflow_tool_id` names no tool.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workflow_tool_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workflow tool deleted | **application/json**: [SimpleResultResponse](#simpleresultresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [GET] /workspaces/{workspace_id}/workflow-tools/{workflow_tool_id}
**Read one workflow tool**

`synced` is false once the app's published workflow moved past the
version this tool captured. Answers 404 when `workflow_tool_id` names
no tool.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workflow_tool_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workflow tool | **application/json**: [WorkflowToolResponse](#workflowtoolresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [PUT] /workspaces/{workspace_id}/workflow-tools/{workflow_tool_id}
**Replace a workflow tool**

Full replace: name, label, icon, description, parameters, privacy
policy, and labels become the request's. The tool keeps backing the
same workflow app. Answers 404 when `workflow_tool_id` names no tool
and 400 for a duplicate name or an app whose published workflow is
gone.

#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workflow_tool_id | path |  | Yes | string |
| workspace_id | path |  | Yes | string |

#### Request Body

| Required | Schema |
| -------- | ------ |
|  Yes | **application/json**: [WorkflowToolSetPayload](#workflowtoolsetpayload)<br> |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workflow tool replaced | **application/json**: [WorkflowToolResponse](#workflowtoolresponse)<br> |
| 422 | Validation error | **application/json**: [ErrorBody](#errorbody)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

### [POST] /workspaces/{workspace_id}:switch
#### Parameters

| Name | Located in | Description | Required | Schema |
| ---- | ---------- | ----------- | -------- | ------ |
| workspace_id | path |  | Yes | string |

#### Responses

| Code | Description | Schema |
| ---- | ----------- | ------ |
| 200 | Workspace detail | **application/json**: [WorkspaceDetailResponse](#workspacedetailresponse)<br> |
| default | Error | **application/json**: [ErrorBody](#errorbody)<br> |

---
### Schemas

#### AccountPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| email | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |

#### AccountResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| account | [AccountPayload](#accountpayload) |  | No |
| default_workspace_id | string |  | No |
| subject_email | string |  | No |
| subject_issuer | string |  | No |
| subject_type | [SubjectType](#subjecttype) |  | Yes |
| workspaces | [ [WorkspacePayload](#workspacepayload) ], <br>**Default:**  |  | No |

#### AdvancedChatNodeRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| files | object | Files keyed by the file variable name (a start variable or #node.var#) | No |
| inputs | object | Overrides for what the last draft run saved. Keys are the node's own inputs and depend on its type: a reference to another node's output such as #<node_id>.text# (node id, not title), or a local name such as arg1 for a template transform or query for a question classifier. An input the node does not read, or an environment variable, is rejected with the list of inputs it reads. A start node takes its own variables and is not checked. | No |
| query | string | The user message the node sees as sys.query. | No |

#### AdvancedChatRunPayload

A chat run against an advanced-chat (chatflow) app, which can also pin a workflow version.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| attachments | [ string ] | Files attached to the run itself (the app's `sys.files`), not to a variable | No |
| auto_generate_name | boolean, <br>**Default:** true | Let the server name a new conversation | No |
| conversation_id | string | Continue an existing conversation | No |
| files | object | Files keyed by the app's file variable name; each becomes that variable's value. Give a list for a file-list variable | No |
| inputs | object | Variables declared by the app. The exact shape is per app: read `input_schema` from describe.console_app, or describe.roster_agent for a standalone Agent. A file variable takes a Dify file mapping (remote url or upload id) here, or a local path in `files`, not both. | No |
| query | string | User message | Yes |
| workflow_id | string | Pin a published workflow version | No |
| workspace_id | string | Workspace that owns the app | No |

#### AdvancedChatWebApp

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| chat_color_theme | string |  | No |
| chat_color_theme_inverted | boolean |  | No |
| copyright | string |  | No |
| custom_disclaimer | string |  | No |
| default_language | string |  | No |
| description | string |  | No |
| enabled | boolean |  | Yes |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| input_placeholder | string |  | No |
| privacy_policy | string |  | No |
| show_workflow_steps | boolean |  | No |
| title | string |  | No |
| url | string |  | No |
| use_icon_as_answer_icon | boolean |  | No |

#### AdvancedChatWebAppPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| chat_color_theme | string | Chat colour, e.g. #1C64F2 | No |
| chat_color_theme_inverted | boolean | Invert the chat colours | No |
| copyright | string | Footer copyright text | No |
| custom_disclaimer | string | Disclaimer shown on the page | No |
| default_language | string | Language code, e.g. en-US | No |
| description | string | Page description | No |
| enabled | boolean | Turn the web app on or off | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| input_placeholder | string | Placeholder of the chat input | No |
| privacy_policy | string | Privacy policy URL | No |
| show_workflow_steps | boolean | Show each node step to users | No |
| title | string | Page title | No |
| use_icon_as_answer_icon | boolean | Show the app icon on answers | No |

#### AgentAppInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| max_active_requests | integer |  | No |
| name | string |  | Yes |
| role | string |  | No |
| use_icon_as_answer_icon | boolean |  | No |

#### AgentAppInfoPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | Pass an empty string to clear | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| max_active_requests | integer | Concurrent run cap; 0 uses the server default. The server-wide cap still applies | No |
| name | string | App name | No |
| role | string | The agent's role; empty string clears it | No |
| use_icon_as_answer_icon | boolean | Show the app icon on answers | No |

#### AgentServiceApi

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_ready | boolean |  | Yes |
| api_rph | integer |  | No |
| api_rpm | integer |  | No |
| base_url | string |  | Yes |
| enabled | boolean |  | Yes |

#### AgentWebApp

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_ready | boolean |  | Yes |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| chat_color_theme | string |  | No |
| chat_color_theme_inverted | boolean |  | No |
| copyright | string |  | No |
| custom_disclaimer | string |  | No |
| default_language | string |  | No |
| description | string |  | No |
| enabled | boolean |  | Yes |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| input_placeholder | string |  | No |
| privacy_policy | string |  | No |
| title | string |  | No |
| url | string |  | No |
| use_icon_as_answer_icon | boolean |  | No |

#### AlreadySubmittedError

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| AlreadySubmittedError |  |  |  |

#### ApiProviderSchemaType

Enum class for api provider schema type.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ApiProviderSchemaType | string, <br>**Available values:** "openai_actions", "openai_plugin", "openapi", "swagger" | Enum class for api provider schema type. |  |

#### ApiToolProviderListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |

#### ApiToolProviderListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [ApiToolProviderRow](#apitoolproviderrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### ApiToolProviderPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Auth configuration the provider's calls send | Yes |
| custom_disclaimer | string |  | No |
| icon | [ToolEmojiIcon](#toolemojiicon) | Emoji tile the workspace shows for the provider | Yes |
| labels | [ string ] |  | No |
| name | string | Provider name; on update it may differ from the path to rename | Yes |
| privacy_policy | string |  | No |
| schema | string | The schema text that defines the provider's tools | Yes |
| schema_type | [ApiProviderSchemaType](#apiproviderschematype) |  | Yes |

#### ApiToolProviderResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Masked secret values; never the stored secrets | Yes |
| custom_disclaimer | string |  | Yes |
| description | string |  | No |
| icon | [ToolEmojiIcon](#toolemojiicon) |  | Yes |
| labels | [ string ] |  | Yes |
| name | string |  | Yes |
| privacy_policy | string |  | Yes |
| schema | string |  | Yes |
| schema_type | [ApiProviderSchemaType](#apiproviderschematype) |  | Yes |
| tools | [ string ] | Names of the tools the schema defines | Yes |

#### ApiToolProviderRow

One API tool provider summary, as a workspace list shows it.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| icon | object<br>string |  | Yes |
| labels | [ string ] |  | Yes |
| name | string |  | Yes |
| tools | [ string ] | Names of the tools the provider's schema defines | Yes |

#### AppApiKeyListResponse

Every API key of one app; unpaginated, as the console lists them.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [AppApiKeyRow](#appapikeyrow) ] |  | Yes |

#### AppApiKeyRow

One app API key; `token` is the full secret, as the console returns it.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | No |
| id | string |  | Yes |
| last_used_at | integer |  | No |
| token | string |  | Yes |

#### AppDescribeInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| id | string |  | Yes |
| is_agent | boolean | True for agent-chat and advanced-chat apps | No |
| mode | string |  | Yes |
| name | string |  | Yes |
| service_api_enabled | boolean |  | Yes |
| updated_at | string |  | No |

#### AppDescribeQuery

`?fields=` allow-list for GET /apps/<id>.

Empty / omitted → all blocks. Unknown member → ValidationError → 422.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| fields | string |  | No |

#### AppDescribeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| info | [AppDescribeInfo](#appdescribeinfo) |  | No |
| input_schema | object |  | No |
| parameters | object |  | No |

#### AppDslExportQuery

Query parameters for GET /apps/<app_id>/dsl.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| include_secret | boolean | Include secret values in plaintext in the exported DSL | No |
| workflow_id | string | Export a specific workflow version instead of the current draft | No |

#### AppDslExportResponse

Export DSL response.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | string | DSL YAML string | Yes |
| draft_hash | string | Hash of the draft's graph, features, environment variables and conversation variables; pass it to the import to refuse overwriting newer edits | No |

#### AppDslImportPayload

Request body for POST /workspaces/<workspace_id>/apps/imports.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string | Existing app ID to overwrite (workflow/advanced-chat apps only) | No |
| description | string | Override the app description from the DSL | No |
| draft_hash | string | draft_hash from the export or restore this import is based on. The import fails if the draft's graph, features, environment variables or conversation variables changed since. Requires app_id | No |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| mode | string, <br>**Available values:** "yaml-content", "yaml-url" | Import mode: yaml-content or yaml-url<br>*Enum:* `"yaml-content"`, `"yaml-url"` | Yes |
| name | string | Override the app name from the DSL | No |
| yaml_content | string | Inline YAML DSL string (required when mode is yaml-content) | No |
| yaml_url | string | Remote URL to fetch YAML from (required when mode is yaml-url) | No |

#### AppDslImportResponse

`Import` plus the server-built next step for a pending import.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string |  | No |
| app_mode | [AppMode](#appmode) |  | No |
| current_dsl_version | string, <br>**Default:** 0.7.0 |  | No |
| error | string |  | No |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| id | string |  | Yes |
| imported_dsl_version | string |  | No |
| permission_keys | [ string ] |  | No |
| status | [ImportStatus](#importstatus) |  | Yes |
| warnings | [ [DslImportWarning](#dslimportwarning) ] |  | No |

#### AppFolderPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| files | object | The folder this app or Agent was exported as, edited; app.yaml at its root | Yes |

#### AppInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| id | string |  | Yes |
| mode | string |  | Yes |
| name | string |  | Yes |

#### AppInfoPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | Pass an empty string to clear | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| max_active_requests | integer | Concurrent run cap; 0 uses the server default. The server-wide cap still applies | No |
| name | string | App name | No |

#### AppListQuery

mode is a closed enum of listable app types.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| mode | [SupportedAppType](#supportedapptype) | Only list apps of this type | No |
| name | string | Filter by a name substring; an app id returns that one app and ignores `mode` | No |
| page | integer, <br>**Default:** 1 |  | No |
| workspace_id | string | Only the apps of this workspace; leave it out to list the apps of every workspace | No |

#### AppListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [AppListRow](#applistrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### AppListRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| id | string |  | Yes |
| mode | [AppMode](#appmode) | The app's mode, such as workflow, advanced-chat, chat, agent-chat or completion; it decides which operations run or test the app | Yes |
| name | string |  | Yes |
| updated_at | string |  | No |
| workspace_id | string |  | No |
| workspace_name | string |  | No |

#### AppMcpServerPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | What the tool does; the app's own description when never set | No |
| enabled | boolean |  | Yes |
| parameters | object | What each input means, by input name | No |

#### AppMcpServerResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | What the tool does; an agent reads it to decide when to call it | No |
| enabled | boolean |  | Yes |
| parameters | object<br>[ object ]<br>string | What each input means, by input name; an older server may hold another shape | No |

#### AppMode

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| AppMode | string, <br>**Available values:** "advanced-chat", "agent", "agent-chat", "channel", "chat", "completion", "rag-pipeline", "workflow" |  |  |

#### AppPackageCheckResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| changes | [ [FolderChangeRow](#folderchangerow) ] | What saving the folder would change; empty when nothing | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| issues | [ [FolderIssueRow](#folderissuerow) ] |  | Yes |
| savable | boolean | Import saves this folder. A draft may be saved with unfinished steps, as on the canvas; fix every error before publishing | Yes |
| valid | boolean | No error-severity issues | Yes |

#### AppPackageImportResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| changes | [ [FolderChangeRow](#folderchangerow) ] | What saving the folder would change; empty when nothing | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| issues | [ [FolderIssueRow](#folderissuerow) ] |  | Yes |
| savable | boolean | Import saves this folder. A draft may be saved with unfinished steps, as on the canvas; fix every error before publishing | Yes |
| saved | boolean | The folder was saved over the draft. False when it is not savable, changes nothing, or the save failed | Yes |
| valid | boolean | No error-severity issues | Yes |

#### AppSettingsInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| max_active_requests | integer |  | No |
| name | string |  | Yes |

#### AppTracing

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| capture_agent | boolean | Whether an Agent's inner steps are sent too | Yes |
| capture_content | boolean | Whether prompts, answers and tool content are sent too | Yes |
| enabled | boolean |  | Yes |
| tracing_provider | string |  | Yes |

#### AppTracingPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| capture_agent | boolean, <br>**Default:** true | Send an Agent's inner steps too | No |
| capture_content | boolean | Send prompts, answers and tool content too | No |
| enabled | boolean |  | Yes |
| tracing_provider | string | A service whose keys are saved for this app, such as langfuse | No |

#### AppTriggerListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [AppTriggerRow](#apptriggerrow) ] |  | Yes |

#### AppTriggerPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| enabled | boolean |  | Yes |

#### AppTriggerRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| node_id | string |  | Yes |
| provider | string |  | Yes |
| status | string | Only an `enabled` trigger starts the app | Yes |
| title | string |  | Yes |
| type | string |  | Yes |

#### AppWebhookResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| node_id | string |  | Yes |
| test_url | string | Starts a test of the draft while someone listens on the canvas | Yes |
| url | string | Starts the published app | Yes |

#### BinaryFileResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| BinaryFileResponse | string |  |  |

#### ButtonStyle

Button styles for user actions.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ButtonStyle | string, <br>**Available values:** "accent", "default", "ghost", "primary" | Button styles for user actions. |  |

#### ChangeKind

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ChangeKind | string, <br>**Available values:** "added", "changed", "removed" |  |  |

#### ChatAppInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| max_active_requests | integer |  | No |
| name | string |  | Yes |
| use_icon_as_answer_icon | boolean |  | No |

#### ChatAppInfoPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | Pass an empty string to clear | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| max_active_requests | integer | Concurrent run cap; 0 uses the server default. The server-wide cap still applies | No |
| name | string | App name | No |
| use_icon_as_answer_icon | boolean | Show the app icon on answers | No |

#### ChatRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| attachments | [ string ] | Files attached to the run itself (the app's `sys.files`), not to a variable | No |
| auto_generate_name | boolean, <br>**Default:** true | Let the server name a new conversation | No |
| conversation_id | string | Continue an existing conversation | No |
| files | object | Files keyed by the app's file variable name; each becomes that variable's value. Give a list for a file-list variable | No |
| inputs | object | Variables declared by the app. The exact shape is per app: read `input_schema` from describe.console_app, or describe.roster_agent for a standalone Agent. A file variable takes a Dify file mapping (remote url or upload id) here, or a local path in `files`, not both. | No |
| query | string | User message | Yes |
| workspace_id | string | Workspace that owns the app | No |

#### ChatWebApp

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| chat_color_theme | string |  | No |
| chat_color_theme_inverted | boolean |  | No |
| copyright | string |  | No |
| custom_disclaimer | string |  | No |
| default_language | string |  | No |
| description | string |  | No |
| enabled | boolean |  | Yes |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| input_placeholder | string |  | No |
| privacy_policy | string |  | No |
| title | string |  | No |
| url | string |  | No |
| use_icon_as_answer_icon | boolean |  | No |

#### ChatWebAppPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| chat_color_theme | string | Chat colour, e.g. #1C64F2 | No |
| chat_color_theme_inverted | boolean | Invert the chat colours | No |
| copyright | string | Footer copyright text | No |
| custom_disclaimer | string | Disclaimer shown on the page | No |
| default_language | string | Language code, e.g. en-US | No |
| description | string | Page description | No |
| enabled | boolean | Turn the web app on or off | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| input_placeholder | string | Placeholder of the chat input | No |
| privacy_policy | string | Privacy policy URL | No |
| title | string | Page title | No |
| use_icon_as_answer_icon | boolean | Show the app icon on answers | No |

#### CheckDependenciesResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| leaked_dependencies | [ [PluginDependency](#plugindependency) ] |  | No |

#### CheckDependenciesResult

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| leaked_dependencies | [ [PluginDependency](#plugindependency) ] |  | No |

#### CompletionRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| attachments | [ string ] | Files attached to the run itself (the app's `sys.files`), not to a variable | No |
| files | object | Files keyed by the app's file variable name; each becomes that variable's value. Give a list for a file-list variable | No |
| inputs | object | Variables declared by the app. The exact shape is per app: read `input_schema` from describe.console_app, or describe.roster_agent for a standalone Agent. A file variable takes a Dify file mapping (remote url or upload id) here, or a local path in `files`, not both. | No |
| query | string | Prompt text; most completion apps take their input through `inputs` | No |
| workspace_id | string | Workspace that owns the app | No |

#### CreateAppPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | App description | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| name | string | App name | Yes |

#### CreateRosterAgentPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | App description | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| name | string | App name | Yes |
| role | string | What the Agent is, such as researcher | No |

#### CreatedAppResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string |  | Yes |
| mode | string |  | Yes |
| name | string |  | Yes |

#### CreatedRosterAgentResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| name | string |  | Yes |

#### CredentialFormField

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| label | string |  | Yes |
| name | string |  | Yes |
| options | [ string ] | Allowed values, when the field is a choice | Yes |
| placeholder | string |  | Yes |
| required | boolean |  | Yes |
| show_on | [ object ] | Show this field only when these other fields have these values | Yes |
| type | string |  | Yes |

#### CredentialRef

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| name | string |  | Yes |

#### CredentialWriteResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| active | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| id | string |  | Yes |
| name | string |  | Yes |

#### CustomModelRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| active_credential | [CredentialRef](#credentialref) |  | Yes |
| model | string |  | Yes |
| model_type | string |  | Yes |

#### DatasetCreatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | Knowledge base description | No |
| embedding_model | string | Embedding model name. Use the `model` field from [Get Available Models](/api-reference/models/get-available-models) with `model_type=text-embedding`. | No |
| embedding_model_provider | string | Embedding model provider. Use the `provider` field from [Get Available Models](/api-reference/models/get-available-models) with `model_type=text-embedding`. | No |
| external_knowledge_api_id | string | External knowledge API id (required when `provider` is `external`). | No |
| external_knowledge_id | string | External knowledge base id (required when `provider` is `external`). | No |
| indexing_technique | [DatasetIndexingTechnique](#datasetindexingtechnique) | `high_quality` uses embedding models; `economy` uses keyword indexing. | No |
| name | string | Knowledge base name | Yes |
| permission | [DatasetPermission](#datasetpermission) | Legacy dataset permission. Only `only_me` and `all_team_members` are supported when RBAC is disabled. Ignored when RBAC is enabled. | No |
| provider | [DatasetProvider](#datasetprovider) | `vendor` for internal knowledge bases, `external` for external ones. | No |
| retrieval_model | object | Retrieval model configuration as a JSON object. | No |

#### DatasetDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| description | string |  | Yes |
| embedding_model | string |  | Yes |
| embedding_model_provider | string |  | Yes |
| external_knowledge_api_id | string |  | Yes |
| external_knowledge_id | string |  | Yes |
| id | string |  | Yes |
| indexing_technique | string |  | Yes |
| name | string |  | Yes |
| partial_member_list | [ string ] | Member IDs for a legacy partial-members knowledge base; null when not applicable. | No |
| permission | string |  | Yes |
| provider | string |  | Yes |
| retrieval_model | object |  | Yes |
| updated_at | integer |  | Yes |

#### DatasetIndexingTechnique

How a knowledge base indexes its documents.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DatasetIndexingTechnique | string, <br>**Available values:** "economy", "high_quality" | How a knowledge base indexes its documents. |  |

#### DatasetListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| for_workflow | boolean | Add each row's `node_data`, for a workflow's knowledge step | No |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| query | string | Words to match in the knowledge base name | No |

#### DatasetListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [DatasetWorkflowRow](#datasetworkflowrow)<br>[DatasetRow](#datasetrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### DatasetPartialMemberPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| user_id | string (uuid) |  | Yes |

#### DatasetPermission

Who can reach a knowledge base.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DatasetPermission | string, <br>**Available values:** "all_team_members", "only_me", "partial_members" | Who can reach a knowledge base. |  |

#### DatasetProvider

Whether the knowledge base indexes locally or proxies an external knowledge API.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DatasetProvider | string, <br>**Available values:** "external", "vendor" | Whether the knowledge base indexes locally or proxies an external knowledge API. |  |

#### DatasetResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| description | string |  | Yes |
| embedding_model | string |  | Yes |
| embedding_model_provider | string |  | Yes |
| external_knowledge_api_id | string |  | Yes |
| external_knowledge_id | string |  | Yes |
| id | string |  | Yes |
| indexing_technique | string |  | Yes |
| name | string |  | Yes |
| permission | string |  | Yes |
| provider | string |  | Yes |
| retrieval_model | object |  | Yes |
| updated_at | integer |  | Yes |

#### DatasetRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| description | string |  | Yes |
| document_count | integer |  | Yes |
| embedding_model | string |  | Yes |
| embedding_model_provider | string |  | Yes |
| external_knowledge_api_id | string |  | Yes |
| external_knowledge_id | string |  | Yes |
| id | string |  | Yes |
| indexing_technique | string |  | Yes |
| name | string |  | Yes |
| permission | string |  | Yes |
| provider | string |  | Yes |
| retrieval_model | object |  | Yes |
| updated_at | integer |  | Yes |
| usable | boolean | false when its embedding model isn't available in this workspace | Yes |

#### DatasetUpdatePayload

Patchable knowledge-base settings.

Indexing settings are fixed after creation: `indexing_technique`,
`embedding_model`, and `embedding_model_provider` rebuild the whole index, so
they are absent here and rejected as unknown fields.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| external_knowledge_api_id | string | External knowledge API id. Omit to keep the current binding. | No |
| external_knowledge_id | string | External knowledge base id. Omit to keep the current binding. | No |
| external_retrieval_model | object | Retrieval model configuration for external knowledge bases as a JSON object. | No |
| icon_info | object | Icon metadata as a JSON object. | No |
| name | string | Knowledge base name. Omit to keep the current name. | No |
| partial_member_list | [ [DatasetPartialMemberPayload](#datasetpartialmemberpayload) ] | Member ids granted access when `permission` is `partial_members`. | No |
| permission | [DatasetPermission](#datasetpermission) |  | No |
| retrieval_model | object | Retrieval model configuration as a JSON object. | No |
| summary_index_setting | object | Summary index settings as a JSON object. | No |

#### DatasetWorkflowRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| description | string |  | Yes |
| document_count | integer |  | Yes |
| embedding_model | string |  | Yes |
| embedding_model_provider | string |  | Yes |
| external_knowledge_api_id | string |  | Yes |
| external_knowledge_id | string |  | Yes |
| id | string |  | Yes |
| indexing_technique | string |  | Yes |
| name | string |  | Yes |
| node_data | [KnowledgeRetrievalFragment](#knowledgeretrievalfragment) | Merge into a knowledge-retrieval node's data and set query_variable_selector; to search several bases, join their dataset_ids. For rerank or weights read describe node_type | Yes |
| permission | string |  | Yes |
| provider | string |  | Yes |
| retrieval_model | object |  | Yes |
| updated_at | integer |  | Yes |
| usable | boolean | false when its embedding model isn't available in this workspace | Yes |

#### DefaultModelPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| model | string |  | Yes |
| provider | string | Provider id such as langgenius/openai/openai | Yes |

#### DefaultModelResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| model | string | Null when no default is set for the type | Yes |
| model_type | string |  | Yes |
| provider | string | Null when no default is set for the type | Yes |

#### DeploymentEdition

Enum representing the deployment edition of the platform.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DeploymentEdition | string, <br>**Available values:** "CLOUD", "COMMUNITY", "ENTERPRISE" | Enum representing the deployment edition of the platform. |  |

#### DeviceCodeRequest

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| client_id | string |  | Yes |
| device_label | string |  | Yes |

#### DeviceCodeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| device_code | string |  | Yes |
| expires_in | integer |  | Yes |
| interval | integer |  | Yes |
| user_code | string |  | Yes |
| verification_uri | string |  | Yes |

#### DeviceFlowError

Device-flow error codes: the RFC 8628 ones plus Dify's own.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DeviceFlowError | string, <br>**Available values:** "access_denied", "already_resolved", "approval_outcome_unknown", "approval_superseded", "approve_in_progress", "authorization_pending", "expired_or_unknown", "expired_token", "slow_down", "state_lost", "unsupported_client" | Device-flow error codes: the RFC 8628 ones plus Dify's own. |  |

#### DeviceFlowErrorResponse

RFC 8628-style device-flow error. These routes keep the OAuth ``{"error": code}`` shape
instead of ``ErrorBody`` because device clients parse it.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| error | [DeviceFlowError](#deviceflowerror) |  | Yes |

#### DeviceLookupQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| user_code | string |  | Yes |

#### DeviceLookupResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| client_id | string |  | No |
| expires_in_remaining | integer |  | No |
| valid | boolean |  | Yes |

#### DeviceMutateRequest

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| user_code | string |  | Yes |

#### DeviceMutateResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| status | string |  | Yes |

#### DevicePollRequest

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| client_id | string |  | Yes |
| device_code | string |  | Yes |

#### DeviceTokenResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| account | [AccountPayload](#accountpayload) |  | No |
| default_workspace_id | string |  | No |
| expires_at | string |  | Yes |
| subject_email | string |  | No |
| subject_issuer | string |  | No |
| subject_type | [SubjectType](#subjecttype) |  | Yes |
| token | string |  | Yes |
| token_id | string |  | Yes |
| workspaces | [ [WorkspacePayload](#workspacepayload) ], <br>**Default:**  |  | No |

#### DocumentAndBatchResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| batch | string |  | Yes |
| document | [DocumentResponse](#documentresponse) |  | Yes |

#### DocumentBatchItem

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| completed_segments | integer |  | Yes |
| display_status | [DocumentDisplayStatus](#documentdisplaystatus) |  | Yes |
| error | string |  | Yes |
| id | string |  | Yes |
| total_segments | integer |  | Yes |

#### DocumentCreateByTextPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| doc_form | [DocumentForm](#documentform) | `text_model` for standard chunking, `hierarchical_model` for parent-child, `qa_model` for question-answer pairs. Defaults to the knowledge base's form. | No |
| doc_language | string | Language of the document. | No |
| embedding_model | string |  | No |
| embedding_model_provider | string |  | No |
| indexing_technique | [DatasetIndexingTechnique](#datasetindexingtechnique) | Required for the first document when the knowledge base has no technique; later documents inherit the knowledge base's. | No |
| name | string | Document name. | Yes |
| process_rule | object | Processing rules for chunking as a JSON object. | No |
| retrieval_model | object | Retrieval model configuration. | No |
| text | string | Document text content. | Yes |

#### DocumentDisplayStatus

Public document status shared with the legacy service API.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DocumentDisplayStatus | string, <br>**Available values:** "archived", "available", "disabled", "error", "indexing", "paused", "queuing" | Public document status shared with the legacy service API. |  |

#### DocumentForm

Chunking shape of a document.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| DocumentForm | string, <br>**Available values:** "hierarchical_model", "qa_model", "text_model" | Chunking shape of a document. |  |

#### DocumentIndexingStatusResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| batch | string |  | Yes |
| display_status | [DocumentDisplayStatus](#documentdisplaystatus) |  | Yes |
| documents | [ [DocumentBatchItem](#documentbatchitem) ] |  | Yes |
| error | string |  | Yes |

#### DocumentListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| query | string | Words to match in the document name | No |

#### DocumentListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [DocumentResponse](#documentresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### DocumentResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| archived | boolean |  | Yes |
| completed_at | integer |  | Yes |
| created_at | integer |  | Yes |
| data_source_type | string |  | Yes |
| dataset_id | string |  | Yes |
| display_status | [DocumentDisplayStatus](#documentdisplaystatus) |  | Yes |
| doc_form | string |  | Yes |
| doc_language | string |  | Yes |
| document_process_rule | object |  | Yes |
| enabled | boolean |  | Yes |
| error | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |
| updated_at | integer |  | Yes |

#### DocumentUpdateByTextPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| doc_form | [DocumentForm](#documentform) | `text_model` for standard chunking, `hierarchical_model` for parent-child, `qa_model` for question-answer pairs. Defaults to the knowledge base's form. | No |
| name | string | Document name. | No |
| process_rule | object | Processing rules for chunking as a JSON object. | No |
| text | string | Document text content. | No |

#### DocumentUpdateResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| document | [DocumentResponse](#documentresponse) |  | Yes |

#### DraftWorkflowRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| attachments | [ string ] | Files attached to the run itself (the app's `sys.files`), not to a variable | No |
| files | object | Files keyed by the app's file variable name; each becomes that variable's value. Give a list for a file-list variable | No |
| inputs | object | Variables declared by the app. The exact shape is per app: read `input_schema` from describe.console_app, or describe.roster_agent for a standalone Agent. A file variable takes a Dify file mapping (remote url or upload id) here, or a local path in `files`, not both. | No |
| workspace_id | string | Workspace that owns the app | No |

#### DslCheckPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string | Check against this existing app's mode, as an overwrite import would | No |
| yaml_content | string | The DSL to check, as YAML text | Yes |

#### DslCheckResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| issues | [ [DslIssueRow](#dslissuerow) ] |  | Yes |
| valid | boolean | No error-severity issues | Yes |

#### DslImportWarning

Something an import could not carry over as written, such as a reference missing in the target workspace, or a
step after the save that failed.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| code | string |  | Yes |
| details | object |  | No |
| message | string |  | Yes |
| path | string |  | Yes |

#### DslIssueRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| code | string |  | Yes |
| loc | [ string<br>integer ] |  | Yes |
| message | string |  | Yes |
| node_id | string |  | Yes |
| severity | string | error: import refuses it; warning: import allows it, the release check does not | Yes |

#### EnvVariableListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [EnvVariableRow](#envvariablerow) ] |  | Yes |

#### EnvVariableRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | No |
| id | string | What set and delete take to address this variable | Yes |
| name | string | What nodes use to refer to this variable | Yes |
| value |  | The value; a secret with a value is masked, an empty one reads as empty | Yes |
| value_type | string |  | Yes |

#### EnvVariableSetPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | What the variable is for | No |
| name | string | Variable name | Yes |
| value |  | The value; sending the masked value of an existing secret keeps the stored one | Yes |
| value_type | [EnvVariableValueType](#envvariablevaluetype) | string, number or secret | Yes |

#### EnvVariableValueType

Value types a draft environment variable can hold.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| EnvVariableValueType | string, <br>**Available values:** "number", "secret", "string" | Value types a draft environment variable can hold. |  |

#### ErrorBody

Canonical non-2xx body. ``code`` is typed ``str`` (not the enum) so the
generated client schema stays an open enum — old CLIs keep parsing when a
future server adds a code. Formatter tests pin emitted values to the enum.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| code | string |  | Yes |
| details | [ [ErrorDetail](#errordetail) ] |  | No |
| hint | string |  | No |
| hints | [ [Hint](#hint) ] |  | No |
| message | string |  | Yes |
| status | integer |  | Yes |

#### ErrorDetail

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| loc | [ string<br>integer ] |  | No |
| msg | string |  | Yes |
| type | string |  | Yes |

#### EventStreamResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| EventStreamResponse | string |  |  |

#### ExpiredError

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ExpiredError |  |  |  |

#### FileInputConfig

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| allowed_file_extensions | [ string ] |  | No |
| allowed_file_types | [ [FileType](#filetype) ] |  | No |
| allowed_file_upload_methods | [ [FileTransferMethod](#filetransfermethod) ] |  | No |
| output_variable_name | string |  | Yes |
| type | string |  | No |

#### FileListInputConfig

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| allowed_file_extensions | [ string ] |  | No |
| allowed_file_types | [ [FileType](#filetype) ] |  | No |
| allowed_file_upload_methods | [ [FileTransferMethod](#filetransfermethod) ] |  | No |
| number_limits | integer |  | No |
| output_variable_name | string |  | Yes |
| type | string |  | No |

#### FileResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| conversation_id | string |  | No |
| created_at | integer |  | No |
| created_by | string |  | No |
| extension | string |  | No |
| file_key | string |  | No |
| id | string (uuid) |  | Yes |
| mime_type | string |  | No |
| name | string |  | Yes |
| original_url | string |  | No |
| preview_url | string |  | No |
| reference | string |  | No |
| size | integer |  | Yes |
| source_url | string |  | No |
| tenant_id | string |  | No |
| user_id | string |  | No |

#### FileTransferMethod

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| FileTransferMethod | string, <br>**Available values:** "datasource_file", "local_file", "remote_url", "tool_file" |  |  |

#### FileType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| FileType | string, <br>**Available values:** "audio", "custom", "document", "image", "video" |  |  |

#### FileUploadPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| file | binary | The file to upload; its id can then be used in an app run's file variables | Yes |

#### FolderChangeRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| kind | [ChangeKind](#changekind) |  | Yes |
| subject | string | What would change: a step, connection, setting, Agent, or folder file | Yes |

#### FolderIssueRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| code | string |  | Yes |
| loc | [ string<br>integer ] |  | Yes |
| message | string |  | Yes |
| node_id | string |  | Yes |
| path | string | The folder file it is about; absent for the whole package | Yes |
| severity | string | error: the app would fail as it is; warning: worth a look. `savable` says whether import saves it | Yes |

#### FormInputConfig

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| FormInputConfig | [ParagraphInputConfig](#paragraphinputconfig)<br>[SelectInputConfig](#selectinputconfig)<br>[FileInputConfig](#fileinputconfig)<br>[FileListInputConfig](#filelistinputconfig) |  |  |

#### FormSubmitResponse

200 body for POST /apps/<id>/human-input-forms/<token>:submit: the hint to follow the
resumed run. `extra='forbid'` pins `additionalProperties: false` so the generated contract
is exact rather than an under-annotated open object.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |

#### HealthResponse

Liveness payload for `GET /openapi/v1/_health` — no auth required.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ok | boolean |  | Yes |

#### Hint

A next step: the op id to call and its ready input.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| form | [ object ] | Form fields behind the hint's input: a paused run's form inputs, or credentials | No |
| input | object | Ready-to-send input for `op`; unknown values are null | Yes |
| op | string |  | Yes |
| summary | string |  | Yes |

#### HumanInputFormDefinitionResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| expiration_time | integer |  | No |
| form_content | string |  | Yes |
| inputs | [ [FormInputConfig](#forminputconfig) ] |  | No |
| resolved_default_values | object |  | Yes |
| user_actions | [ [UserActionConfig](#useractionconfig) ] |  | No |

#### I18nObject

Model class for i18n object.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| en_US | string |  | Yes |
| ja_JP | string |  | No |
| pt_BR | string |  | No |
| zh_Hans | string |  | No |

#### Import

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string |  | No |
| app_mode | [AppMode](#appmode) |  | No |
| current_dsl_version | string, <br>**Default:** 0.7.0 |  | No |
| error | string |  | No |
| id | string |  | Yes |
| imported_dsl_version | string |  | No |
| permission_keys | [ string ] |  | No |
| status | [ImportStatus](#importstatus) |  | Yes |
| warnings | [ [DslImportWarning](#dslimportwarning) ] |  | No |

#### ImportStatus

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ImportStatus | string, <br>**Available values:** "completed", "completed-with-warnings", "failed", "pending" |  |  |

#### InvalidInputError

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| InvalidInputError |  |  |  |

#### JobState

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| answer | string |  | No |
| conversation_id | string |  | No |
| error | string |  | No |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| id | string |  | Yes |
| message_id | string |  | No |
| note | string | A line for the human when the next step is not a call this login can make | No |
| outputs | object |  | No |
| run_id | string |  | No |
| status | [JobStatus](#jobstatus) |  | Yes |

#### JobStatus

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| JobStatus | string, <br>**Available values:** "failed", "paused", "running", "stopped", "succeeded" |  |  |

#### JobWaitQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| wait_seconds | integer, <br>**Default:** 10 | How long to wait for a final state, at most 10 seconds; 0 looks once and answers without waiting | No |

#### JsonValue

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| JsonValue |  |  |  |

#### KnowledgeBaseListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| query | string | Words to match in the knowledge base name | No |

#### KnowledgeBaseListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [KnowledgeBaseRow](#knowledgebaserow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### KnowledgeBaseRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| document_count | integer |  | Yes |
| id | string |  | Yes |
| indexing_technique | string |  | Yes |
| name | string |  | Yes |
| node_data | [KnowledgeRetrievalFragment](#knowledgeretrievalfragment) | Merge into a knowledge-retrieval node's data and set query_variable_selector; to search several bases, join their dataset_ids. For rerank or weights read describe node_type | Yes |
| provider | string | vendor: indexed in Dify; external: an external knowledge API | Yes |
| usable | boolean | false when its embedding model isn't available in this workspace | Yes |

#### KnowledgeFSConsistencyClass

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| KnowledgeFSConsistencyClass | string, <br>**Available values:** "cache-consistent", "eventual-preview", "path-consistent", "snapshot-consistent" |  |  |

#### KnowledgeFSEntryComparePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| include_semantic_summary | boolean | Whether to generate a bounded semantic change summary. This can consume model quota. | No |
| mode | string, <br>**Available values:** "line", "word" | Comparison granularity. | No |
| new_path | string | Canonical path of the entry to compare. | Yes |
| old_path | string | Canonical path of the baseline entry. | Yes |

#### KnowledgeFSEntryComparisonOperationResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| kind | string, <br>**Available values:** "delete", "equal", "insert" | *Enum:* `"delete"`, `"equal"`, `"insert"` | Yes |
| new_end | integer |  | No |
| new_start | integer |  | No |
| old_end | integer |  | No |
| old_start | integer |  | No |
| text | string |  | Yes |

#### KnowledgeFSEntryComparisonResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| mode | string, <br>**Available values:** "line", "word" | *Enum:* `"line"`, `"word"` | Yes |
| new_path | string |  | Yes |
| old_path | string |  | Yes |
| operations | [ [KnowledgeFSEntryComparisonOperationResponse](#knowledgefsentrycomparisonoperationresponse) ] |  | Yes |
| semantic | [KnowledgeFSEntrySemanticSummaryResponse](#knowledgefsentrysemanticsummaryresponse) |  | No |
| stats | [KnowledgeFSEntryComparisonStatsResponse](#knowledgefsentrycomparisonstatsresponse) |  | Yes |

#### KnowledgeFSEntryComparisonStatsResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| delete | integer |  | Yes |
| equal | integer |  | Yes |
| insert | integer |  | Yes |

#### KnowledgeFSEntryContentMatchResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| end_offset | integer |  | Yes |
| kind | string, <br>**Available values:** "node", "segment" | *Enum:* `"node"`, `"segment"` | Yes |
| metadata | object |  | Yes |
| node_id | string |  | No |
| path | string |  | Yes |
| segment_id | string |  | No |
| snippet | string |  | Yes |
| start_offset | integer |  | Yes |

#### KnowledgeFSEntryContentSearchQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| page_size | integer, <br>**Default:** 20 | Maximum number of results to return (1-100). | No |
| page_token | string | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |
| text | string | Text to find in readable entry content. | Yes |
| timeout_ms | integer | Optional search time budget in milliseconds (1-10000). | No |

#### KnowledgeFSEntryContentSearchResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [KnowledgeFSEntryContentMatchResponse](#knowledgefsentrycontentmatchresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| next_page_token | string | Opaque continuation token for the next page; null when no continuation is available. | No |
| path | string |  | Yes |
| truncated | boolean | Whether operational bounds made the result incomplete, even when no continuation is available. | Yes |

#### KnowledgeFSEntryInspectQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |

#### KnowledgeFSEntryListQuery

List direct children in stable Agent Knowledge Base traversal order.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| page_size | integer, <br>**Default:** 20 | Maximum number of results to return (1-100). | No |
| page_token | string | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |

#### KnowledgeFSEntryListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| data | [ [KnowledgeFSEntryResponse](#knowledgefsentryresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| next_page_token | string | Opaque continuation token for the next page; null when no continuation is available. | No |
| path | string |  | Yes |
| preview | boolean |  | No |
| truncated | boolean | Whether operational bounds made the result incomplete, even when no continuation is available. | Yes |

#### KnowledgeFSEntryMetadataResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| content_type | string |  | No |
| metadata | object |  | Yes |
| parser_status | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| path | string |  | Yes |
| preview | boolean |  | No |
| resource_type | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | Yes |
| sha256 | string |  | No |
| size_bytes | integer |  | No |
| target_id | string |  | Yes |
| version | integer |  | No |

#### KnowledgeFSEntryReadContentQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| page_size | integer, <br>**Default:** 100 | Maximum source segments to read (1-100); ignored when the selected entry has one bounded content value. | No |
| page_token | string | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |

#### KnowledgeFSEntryReadContentResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| content_type | string |  | Yes |
| has_more | boolean |  | Yes |
| next_page_token | string | Opaque continuation token for the next page; null when no continuation is available. | No |
| path | string |  | Yes |
| text | string |  | Yes |
| truncated | boolean | Whether operational bounds made the content incomplete, even when no continuation is available. | Yes |

#### KnowledgeFSEntryResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| kind | string, <br>**Available values:** "directory", "resource" | *Enum:* `"directory"`, `"resource"` | Yes |
| metadata | object |  | Yes |
| name | string |  | Yes |
| path | string |  | Yes |
| resource_type | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| target_id | string |  | No |
| version | integer |  | No |

#### KnowledgeFSEntrySearchQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| metadata_key | string | Exact metadata key; metadata_value must be supplied with it. | No |
| metadata_value | string | Exact metadata value; metadata_key must be supplied with it. | No |
| name_contains | string |  | No |
| page_size | integer, <br>**Default:** 20 | Maximum number of results to return (1-100). | No |
| page_token | string | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |
| resource_type | [KnowledgeFSResourceType](#knowledgefsresourcetype) |  | No |

#### KnowledgeFSEntrySemanticChangeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| category | string |  | Yes |
| evidence | [ string ] |  | Yes |
| summary | string |  | Yes |

#### KnowledgeFSEntrySemanticSummaryResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| changes | [ [KnowledgeFSEntrySemanticChangeResponse](#knowledgefsentrysemanticchangeresponse) ] |  | Yes |
| metadata | object |  | Yes |
| model | string |  | No |
| summary | string |  | Yes |

#### KnowledgeFSEntryTreeNodeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| children | [ [KnowledgeFSEntryTreeNodeResponse](#knowledgefsentrytreenoderesponse) ] |  | No |
| kind | string, <br>**Available values:** "directory", "resource" | *Enum:* `"directory"`, `"resource"` | Yes |
| metadata | object |  | Yes |
| name | string |  | Yes |
| path | string |  | Yes |
| resource_type | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| target_id | string |  | No |
| version | integer |  | No |

#### KnowledgeFSEntryTreeQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | [KnowledgeFSConsistencyClass](#knowledgefsconsistencyclass) | Optional Agent Knowledge Base read-consistency policy. | No |
| depth | integer | Maximum tree depth (1-8). | No |
| page_size | integer, <br>**Default:** 20 | Maximum number of results to return (1-100). | No |
| page_token | string | Opaque continuation token returned as next_page_token. Repeat the same query without inspecting the token. | No |
| path | string | Canonical Agent Knowledge Base virtual path under /sources, /knowledge, /evidence, or /workspaces. | Yes |

#### KnowledgeFSEntryTreeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| consistency_class | string | Open response value. Clients must tolerate unknown future values and fall back to generic display behavior. | No |
| has_more | boolean |  | Yes |
| next_page_token | string | Opaque continuation token for the next page; null when no continuation is available. | No |
| path | string |  | Yes |
| preview | boolean |  | No |
| root | [KnowledgeFSEntryTreeNodeResponse](#knowledgefsentrytreenoderesponse) |  | Yes |
| truncated | boolean | Whether operational bounds made the result incomplete, even when no continuation is available. | Yes |

#### KnowledgeFSResourceType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| KnowledgeFSResourceType | string, <br>**Available values:** "artifact", "document", "evidence", "node", "source", "workspace" |  |  |

#### KnowledgeRetrievalFragment

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| dataset_ids | [ string ] |  | Yes |
| multiple_retrieval_config | [MultipleRetrievalFragment](#multipleretrievalfragment) |  | No |
| retrieval_mode | string, <br>**Default:** multiple |  | No |

#### LlmModelBlock

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| completion_params | object |  | No |
| mode | string |  | Yes |
| name | string |  | Yes |
| provider | string |  | Yes |

#### LoadBalancingEntry

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credential_id | string |  | Yes |
| enabled | boolean |  | Yes |
| id | string |  | Yes |
| inherit | boolean | True for the entry that reuses the active credential | Yes |
| name | string |  | Yes |

#### LoadBalancingEntryPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credential_id | string | A saved credential's id; null names the entry that reuses the active credential | No |
| enabled | boolean |  | Yes |

#### LoadBalancingPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| enabled | boolean |  | Yes |
| entries | [ [LoadBalancingEntryPayload](#loadbalancingentrypayload) ] | Desired entries; unlisted ones are deleted | Yes |

#### LoadBalancingSettings

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| enabled | boolean |  | Yes |
| entries | [ [LoadBalancingEntry](#loadbalancingentry) ] |  | Yes |

#### MCPAuthentication

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| client_id | string |  | Yes |
| client_secret | string |  | No |

#### MCPConfiguration

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| sse_read_timeout | number, <br>**Default:** 300 |  | No |
| timeout | number, <br>**Default:** 30 |  | No |

#### MarketplacePluginListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [MarketplacePluginRow](#marketplacepluginrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### MarketplacePluginQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| category | [PluginCategory](#plugincategory) | Only plugins of this category | No |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| query | string | Words to search for; empty lists the most installed plugins | No |

#### MarketplacePluginRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| authorized_category | string | Who vouches for the plugin: langgenius (official), partner or community; workspace install-scope rules check this | Yes |
| brief | string |  | Yes |
| category | string |  | Yes |
| identifier | string | Latest versioned id; pass it to install.plugin | Yes |
| install_count | integer |  | Yes |
| installed | boolean |  | Yes |
| installed_version | string |  | Yes |
| label | string |  | Yes |
| plugin_id | string |  | Yes |
| version | string |  | Yes |

#### McpProviderPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| authentication | [MCPAuthentication](#mcpauthentication) | OAuth client configuration for servers that require it | No |
| configuration | [MCPConfiguration](#mcpconfiguration) | Connection settings such as timeouts; defaults apply when omitted | No |
| headers | object | Extra HTTP headers sent to the server | No |
| icon | string |  | Yes |
| icon_background | string |  | No |
| icon_type | string |  | Yes |
| name | string |  | Yes |
| server_identifier | string |  | Yes |
| server_url | string |  | Yes |

#### McpProviderResponse

An MCP provider with every secret field already masked by the service.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| authentication | [MCPAuthentication](#mcpauthentication) | Masked OAuth client config | Yes |
| configuration | [MCPConfiguration](#mcpconfiguration) |  | Yes |
| icon | string<br>object |  | Yes |
| id | string |  | Yes |
| identity_mode | string |  | Yes |
| is_dynamic_registration | boolean |  | Yes |
| is_team_authorization | boolean | True once the workspace authorized the provider | Yes |
| masked_headers | object |  | Yes |
| name | string |  | Yes |
| server_identifier | string |  | Yes |
| server_url | string | Masked server URL | Yes |
| tools | [ string ] | Names of the tools the server advertised | Yes |
| updated_at | integer |  | Yes |

#### MemberActionResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| result | string, <br>**Default:** success |  | No |

#### MemberInvitePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| email | string |  | Yes |
| role | string, <br>**Available values:** "admin", "normal" | *Enum:* `"admin"`, `"normal"` | Yes |

#### MemberInviteResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| email | string |  | Yes |
| invite_url | string | Null when the account joined at once and needs no link | Yes |
| member_id | string |  | Yes |
| result | string, <br>**Default:** success |  | No |
| role | string |  | Yes |
| tenant_id | string |  | Yes |

#### MemberListQuery

Strict (extra='forbid').

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |

#### MemberListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [MemberResponse](#memberresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### MemberResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| avatar | string |  | No |
| email | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |
| role | string |  | Yes |
| status | string |  | Yes |

#### MemberRoleUpdatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| role | string, <br>**Available values:** "admin", "normal" | *Enum:* `"admin"`, `"normal"` | Yes |

#### MessageMetadata

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| retriever_resources | [ object ], <br>**Default:**  |  | No |
| usage | [UsageInfo](#usageinfo) |  | No |

#### ModelConfigFrom

Which credential table a model's load-balancing entries point at, as the console's config_from.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ModelConfigFrom | string, <br>**Available values:** "custom-model", "predefined-model" | Which credential table a model's load-balancing entries point at, as the console's config_from. |  |

#### ModelCredentialCreatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. | Yes |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |
| name | string |  | No |

#### ModelCredentialUpdatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. Send [__HIDDEN__] for a secret you keep unchanged. | Yes |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |
| name | string |  | No |

#### ModelListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| model_type | [ModelType](#modeltype) | Only models of this type | No |
| page | integer, <br>**Default:** 1 |  | No |
| provider | string | Only this provider's models, such as langgenius/openai/openai | No |
| query | string | Words to match in the model name, label or provider | No |

#### ModelListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [ModelRow](#modelrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### ModelPrice

What the provider's plugin declares, brought to one unit so models can be compared.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| currency | string |  | Yes |
| input | number | Per million input tokens | Yes |
| output | number | Per million output tokens; null when the plugin declares none | Yes |

#### ModelProviderDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| active_credential | [CredentialRef](#credentialref) |  | Yes |
| configured | boolean |  | Yes |
| credential_form | [ [CredentialFormField](#credentialformfield) ] |  | Yes |
| credentials | [ [CredentialRef](#credentialref) ] |  | Yes |
| custom_model_form | [ [CredentialFormField](#credentialformfield) ] |  | Yes |
| custom_models | [ [CustomModelRow](#custommodelrow) ] |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| label | string |  | Yes |
| model_types | [ string ] |  | Yes |
| provider | string | Provider id such as langgenius/openai/openai | Yes |

#### ModelProviderRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| active_credential | [CredentialRef](#credentialref) |  | Yes |
| configured | boolean |  | Yes |
| label | string |  | Yes |
| model_types | [ string ] |  | Yes |
| provider | string | Provider id such as langgenius/openai/openai | Yes |

#### ModelRef

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |

#### ModelRefQuery

The model a credential or settings op addresses, as query parameters.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |

#### ModelRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| context_size | integer | The most tokens it reads at once; null when not declared | No |
| features | [ string ] |  | Yes |
| label | string |  | Yes |
| model | string |  | Yes |
| model_type | string |  | Yes |
| node_model | [LlmModelBlock](#llmmodelblock) | LLM rows: paste as the node's model | No |
| price | [ModelPrice](#modelprice) | List price from the provider's plugin; null when not declared | No |
| provider | string |  | Yes |
| provider_label | string |  | Yes |
| status | string | active means usable now; anything else needs the provider set up | Yes |

#### ModelSettingsPutPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| config_from | [ModelConfigFrom](#modelconfigfrom) | predefined-model: entries point at provider credentials; custom-model: at the model's own | Yes |
| enabled | boolean |  | Yes |
| load_balancing | [LoadBalancingPayload](#loadbalancingpayload) | Load-balancing settings to replace the stored ones | Yes |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |

#### ModelSettingsQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| config_from | [ModelConfigFrom](#modelconfigfrom) | predefined-model: entries point at provider credentials; custom-model: at the model's own | Yes |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |

#### ModelSettingsResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| config_from | [ModelConfigFrom](#modelconfigfrom) | predefined-model: entries point at provider credentials; custom-model: at the model's own | Yes |
| enabled | boolean | False while the model is disabled for this workspace | Yes |
| load_balancing | [LoadBalancingSettings](#loadbalancingsettings) |  | Yes |
| model | string | Model name, as in get.model | Yes |
| model_type | [ModelType](#modeltype) |  | Yes |

#### ModelType

Enum class for model type.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ModelType | string, <br>**Available values:** "llm", "moderation", "rerank", "speech2text", "text-embedding", "tts" | Enum class for model type. |  |

#### MultipleRetrievalFragment

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| reranking_enable | boolean |  | No |
| top_k | integer, <br>**Default:** 4 |  | No |

#### NodeChange

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| fields | [ string ] |  | Yes |
| id | string |  | Yes |
| title | string |  | Yes |
| type | string |  | Yes |

#### NodeRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| files | object | Files keyed by the file variable name (a start variable or #node.var#) | No |
| inputs | object | Overrides for what the last draft run saved. Keys are the node's own inputs and depend on its type: a reference to another node's output such as #<node_id>.text# (node id, not title), or a local name such as arg1 for a template transform or query for a question classifier. An input the node does not read, or an environment variable, is rejected with the list of inputs it reads. A start node takes its own variables and is not checked. | No |

#### NodeTypeDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| default_config | object |  | Yes |
| schema | object |  | Yes |
| type | string |  | Yes |
| version | string |  | Yes |

#### NodeTypeListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [NodeTypeRow](#nodetyperow) ] |  | Yes |

#### NodeTypeRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| type | string |  | Yes |
| version | string |  | Yes |

#### OpenApiErrorCode

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| OpenApiErrorCode | string, <br>**Available values:** "agent_access_disabled", "agent_not_published", "agent_preview_unavailable", "app_deploy_unavailable", "app_folder_invalid", "app_folder_not_exportable", "app_in_use", "app_mode_mismatch", "app_not_published", "app_trigger_not_found", "app_unavailable", "bad_gateway", "bad_request", "catalog_stale", "completion_request_error", "conflict", "conversation_completed", "credential_invalid", "credential_not_found", "credential_oauth_only", "draft_changed", "draft_invalid", "draft_not_found", "dsl_invalid", "end_user_auth_in_trigger_workflow", "end_user_auth_in_workflow_tool", "env_variable_not_found", "file_extension_blocked", "file_too_large", "filename_not_exists", "forbidden", "form_not_found", "internal_server_error", "invalid_param", "job_not_found", "job_not_supported", "knowledge_base_agent_access_blocked", "knowledge_fs_access_denied", "knowledge_fs_conflict", "knowledge_fs_invalid_request", "knowledge_fs_request_rejected", "knowledge_fs_request_too_large", "knowledge_fs_resource_not_found", "knowledge_fs_unavailable", "marketplace_disabled", "marketplace_unavailable", "max_keys_exceeded", "member_license_exceeded", "member_limit_exceeded", "method_not_allowed", "model_currently_not_support", "model_not_found", "no_file_uploaded", "node_not_found", "node_type_not_found", "not_acceptable", "not_found", "one_shot_call_files_differ", "one_shot_call_gone", "one_shot_call_outdated", "one_shot_call_unfinished", "plugin_install_forbidden", "plugin_not_installed", "plugin_service_unavailable", "private_app_access_denied", "provider_not_found", "provider_not_initialize", "provider_quota_exceeded", "rate_limit_error", "recipient_surface_mismatch", "request_entity_too_large", "run_not_found", "run_not_stoppable", "secret_mask_not_secret", "secret_mask_unknown_id", "service_api_disabled", "skill_name_conflict", "skill_name_mismatch", "skill_not_found", "skill_package_invalid", "skill_request_rejected", "skill_version_not_found", "skills_disabled", "test_credentials_not_ready", "too_many_files", "too_many_requests", "tool_not_found", "tracing_not_set_up", "transfers_busy", "trigger_subscription_conflict", "trigger_subscription_limit_exceeded", "trigger_subscription_not_found", "trigger_subscription_provider_error", "trigger_workflow_service_mode_unavailable", "unauthorized", "unknown", "unsupported_file_type", "unsupported_media_type", "upload_archive_invalid", "version_not_found", "version_not_restorable", "webapp_access_requires_ee", "webapp_access_unavailable", "webapp_public_access_disabled", "webhook_not_found" |  |  |

#### OpenApiFormSubmitPayload

The console payload plus local file parts; `_files.merge_files` sets them on `inputs`.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| action | string | ID of the action button the recipient selected. Must match one of the `id` values from the form's `user_actions` list. | Yes |
| files | object | Files keyed by the form's file input name, same convention as the run ops' `files` | No |
| inputs | object | Submitted human input values keyed by output variable name. Use a string for paragraph or select input values, a file mapping for file inputs, and a list of file mappings for file-list inputs. Local file mappings use `transfer_method=local_file` with `upload_file_id`; remote file mappings use `transfer_method=remote_url` with `url` or `remote_url`. | Yes |

#### PaidPlanRequiredError

This feature requires a paid plan.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PaidPlanRequiredError |  | This feature requires a paid plan. |  |

#### ParagraphInputConfig

Form input definition.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| default | [StringSource](#stringsource) | Raw default-value configuration for the paragraph input. Runtime-resolved values are exposed in the surrounding `resolved_default_values` mapping. | No |
| output_variable_name | string |  | Yes |
| type | string |  | No |

#### PluginCategory

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PluginCategory | string, <br>**Available values:** "agent-strategy", "datasource", "extension", "model", "tool", "trigger" |  |  |

#### PluginDeleteResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| deleted | boolean |  | Yes |
| plugin_id | string |  | Yes |

#### PluginDependency

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| current_identifier | string |  | No |
| type | [PluginDependencyType](#plugindependencytype) |  | Yes |
| value | [PluginDependencyGithub](#plugindependencygithub)<br>[PluginDependencyMarketplace](#plugindependencymarketplace)<br>[PluginDependencyPackage](#plugindependencypackage) |  | Yes |

#### PluginDependencyGithub

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| github_plugin_unique_identifier | string |  | Yes |
| package | string |  | Yes |
| repo | string |  | Yes |
| version | string |  | Yes |

#### PluginDependencyMarketplace

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| marketplace_plugin_unique_identifier | string |  | Yes |
| version | string |  | No |

#### PluginDependencyPackage

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| plugin_unique_identifier | string |  | Yes |
| version | string |  | No |

#### PluginDependencyType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PluginDependencyType | string, <br>**Available values:** "github", "marketplace", "package" |  |  |

#### PluginGithubPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| package | string | The name of the .difypkg file attached to that release | Yes |
| repo | string | A public repository, as owner/name | Yes |
| version | string | The release's tag, such as 0.1.0 | Yes |

#### PluginInstallForbiddenError

Plugin install is not allowed here.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PluginInstallForbiddenError |  | Plugin install is not allowed here. |  |

#### PluginInstallPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| identifiers | [ string ] | Versioned plugin ids such as langgenius/openai:0.2.1@sha256…, from get.marketplace.plugin (identifier) | Yes |

#### PluginInstallTaskStatus

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PluginInstallTaskStatus | string, <br>**Available values:** "failed", "pending", "running", "success" |  |  |

#### PluginListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| category | [PluginCategory](#plugincategory) | Only plugins of this category | No |

#### PluginListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [PluginRow](#pluginrow) ] |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |

#### PluginPackagePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| package | binary | The plugin's .difypkg file | Yes |

#### PluginParameterAutoGenerate

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| type | [PluginParameterAutoGenerateType](#pluginparameterautogeneratetype) |  | Yes |

#### PluginParameterAutoGenerateType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| PluginParameterAutoGenerateType | string, <br>**Available values:** "prompt_instruction" |  |  |

#### PluginParameterOption

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| icon | string | The icon of the option, can be a url or a base64 encoded image | No |
| label | [I18nObject](#i18nobject) | The label of the option | Yes |
| show_on | [ [PluginParameterShowOnCondition](#pluginparametershowoncondition) ] | If non-empty, this option is visible only when sibling values match every condition | No |
| value | string | The value of the option | Yes |

#### PluginParameterShowOnCondition

YAML ``show_on`` entry: AND-joined sibling parameter visibility.

The field (or select option) is shown only when every listed sibling's
configured value equals the given string literal.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| value | string | Expected value as a string (YAML literal) | Yes |
| variable | string | Sibling parameter name to read for comparison | Yes |

#### PluginParameterTemplate

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| enabled | boolean | Whether the parameter is jinja enabled | No |

#### PluginProvides

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| model_provider | string | Model provider id this plugin adds, for describe.model_provider | Yes |
| tool_provider | string | Tool provider id this plugin adds, for describe.tool_provider | Yes |

#### PluginRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| category | string |  | Yes |
| identifier | string |  | Yes |
| label | string |  | Yes |
| latest_version | string |  | Yes |
| plugin_id | string |  | Yes |
| provides | [PluginProvides](#pluginprovides) |  | Yes |
| source | string |  | Yes |
| version | string |  | Yes |

#### PluginTaskItem

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| identifier | string |  | Yes |
| message | string |  | Yes |
| plugin_id | string |  | Yes |
| status | [PluginInstallTaskStatus](#plugininstalltaskstatus) |  | Yes |

#### PluginTaskResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| plugins | [ [PluginTaskItem](#plugintaskitem) ] |  | Yes |
| status | [PluginInstallTaskStatus](#plugininstalltaskstatus) |  | Yes |
| task_id | string |  | Yes |

#### PluginTaskStartResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| all_installed | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| task_id | string |  | Yes |

#### ProviderCredentialCreatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. | Yes |
| name | string | Credential name; the server makes one when absent | No |

#### ProviderCredentialUpdatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. Send [__HIDDEN__] for a secret you keep unchanged. | Yes |
| name | string |  | No |

#### PublishPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| marked_comment | string | Version note | No |
| marked_name | string | Version name | No |

#### PublishResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| version_id | string |  | Yes |
| warning | string | Variable references that may read a skipped branch | No |

#### PublishRosterAgentPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| version_note | string | What changed in this version | No |

#### PublishRosterAgentResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| first_publication | boolean | true when the Agent had no published version; its web page and its API were then switched on | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| version | integer |  | Yes |
| version_id | string |  | Yes |

#### ReleaseCheckName

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ReleaseCheckName | string, <br>**Available values:** "draft_valid", "tested" |  |  |

#### ReleaseCheckResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| changes | [WorkflowDiff](#workflowdiff) |  | Yes |
| checks | [ [ReleaseCheckRow](#releasecheckrow) ] |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| issues | [ [DslIssueRow](#dslissuerow) ] |  | Yes |
| ready | boolean | Every check passed; show the human `changes` and ask before publishing | Yes |
| state | [ReleaseState](#releasestate) |  | Yes |

#### ReleaseCheckRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| detail | string |  | Yes |
| name | [ReleaseCheckName](#releasecheckname) |  | Yes |
| passed | boolean |  | Yes |

#### ReleaseState

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| service_api_enabled | boolean |  | Yes |
| webapp_enabled | boolean |  | Yes |

#### RestoreResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| draft_hash | string | Hash of the restored draft's graph, features, environment variables and conversation variables; pass it to a DSL import as draft_hash | Yes |
| result | string |  | Yes |

#### RestoredRosterAgentResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| version_id | string | The version now in the draft; shared skills stay as they were | Yes |

#### RevokeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| status | string |  | Yes |

#### RosterAgentDescribeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| info | [RosterAgentRow](#rosteragentrow) |  | Yes |
| input_schema | object | JSON Schema of what a run takes; null without a published version | No |
| parameters | object | What the published version offers a caller; null without a published version | No |

#### RosterAgentListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| name | string | Filter by a name substring | No |
| page | integer, <br>**Default:** 1 |  | No |
| published | boolean | true lists the Agents that have a published version, false the ones that have none yet | No |

#### RosterAgentListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [RosterAgentRow](#rosteragentrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### RosterAgentRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| app_id | string | Every roster_agent operation takes this id | Yes |
| description | string |  | Yes |
| draft_is_live | boolean | Whether the published version has every change made in the draft | Yes |
| name | string |  | Yes |
| published | boolean | Whether a published version exists. It stays true when the draft was edited since | Yes |
| role | string |  | Yes |
| service_api_enabled | boolean | run.roster_agent needs it on; editing and testing do not | Yes |
| updated_at | dateTime |  | Yes |

#### RosterAgentSkillsPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| skill_ids | [ string ] | Every shared skill the Agent uses, by id from get.skill; one left out is taken away | Yes |

#### RosterAgentSkillsResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [SkillRow](#skillrow) ] |  | Yes |

#### RosterAgentVersionListResponse

Newest first.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [RosterAgentVersionRow](#rosteragentversionrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### RosterAgentVersionRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| created_by | string |  | Yes |
| id | string |  | Yes |
| version | integer | The number its publish answered | Yes |
| version_note | string |  | Yes |

#### RunListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| last_id | string | Cursor: id of the last run on the previous page | No |
| limit | integer, <br>**Default:** 20 |  | No |
| status | string, <br>**Available values:** "failed", "partial-succeeded", "running", "stopped", "succeeded" |  | No |
| triggered_from | string, <br>**Available values:** "app-run", "debugging", "plugin", "schedule", "webhook", <br>**Default:** debugging | debugging: draft test runs, as in the console; app-run: real use by people and other systems; webhook, schedule and plugin: runs a trigger of the published app started<br>*Enum:* `"app-run"`, `"debugging"`, `"plugin"`, `"schedule"`, `"webhook"` | No |

#### RunListResponse

Cursor page of runs; `hints` carries the next page.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [WorkflowRunForListResponse](#workflowrunforlistresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |

#### SelectInputConfig

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| option_source | [StringListSource](#stringlistsource) | Source of options for `select` inputs. Present only when `type` is `select`. | Yes |
| output_variable_name | string |  | Yes |
| type | string |  | No |

#### ServerVersionResponse

Meta endpoint payload for `GET /openapi/v1/_version` — no auth required.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| edition | [DeploymentEdition](#deploymentedition) |  | Yes |
| version | string |  | Yes |

#### ServiceApi

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| base_url | string |  | Yes |
| enabled | boolean |  | Yes |

#### ServiceApiPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| enabled | boolean | Turn the app's Service API on or off | Yes |

#### SessionListQuery

Pagination for GET /account/sessions. Strict (extra='forbid').

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 100 |  | No |
| page | integer, <br>**Default:** 1 |  | No |

#### SessionListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [SessionRow](#sessionrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### SessionRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| client_id | string |  | Yes |
| created_at | string |  | No |
| device_label | string |  | Yes |
| expires_at | string |  | No |
| id | string |  | Yes |
| last_used_at | string |  | No |
| prefix | string |  | Yes |

#### SimpleAccountResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| email | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |

#### SimpleEndUser

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| is_anonymous | boolean |  | Yes |
| session_id | string |  | No |
| type | string |  | Yes |

#### SimpleResultResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| result | string | Operation result. | Yes |

#### SkillDescribeResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| display_name | string |  | Yes |
| draft_hash | string | Opaque; names the draft this was read from | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| icon | string |  | Yes |
| id | string |  | Yes |
| latest_published_version_id | string | Null while the skill has never been published | Yes |
| latest_version | [SkillVersionRow](#skillversionrow) | Null while the skill has never been published | Yes |
| name | string |  | Yes |
| tags | [ string ] |  | Yes |
| updated_at | integer |  | Yes |

#### SkillExportQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| version_id | string | Export this published version instead of the draft | No |

#### SkillImportPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| draft_hash | string | From describe.skill; rejects the overwrite if the draft changed since | No |
| files | object | The skill folder; SKILL.md at its root | Yes |
| skill_id | string | Overwrite this skill's draft; omit to create a new skill | No |

#### SkillImportResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| draft_hash | string | Opaque; names the draft this wrote | Yes |
| file_count | integer |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| id | string |  | Yes |
| name | string |  | Yes |

#### SkillListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| keyword | string | Words to match in the name, display name or description | No |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| tag | [ string ] | Only skills with every one of these tags; repeat to give several | No |

#### SkillListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [SkillRow](#skillrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### SkillPublishPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| publish_note | string | Note for the new version | No |
| version_name | string | Name for the new version | No |

#### SkillPublishResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| created_by | string | Account id that published it | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| id | string |  | Yes |
| publish_note | string |  | Yes |
| version_name | string |  | Yes |
| version_number | integer |  | Yes |

#### SkillRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| display_name | string |  | Yes |
| icon | string |  | Yes |
| id | string |  | Yes |
| latest_published_version_id | string | Null while the skill has never been published | Yes |
| name | string |  | Yes |
| tags | [ string ] |  | Yes |
| updated_at | integer |  | Yes |

#### SkillVersionListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |

#### SkillVersionListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [SkillVersionRow](#skillversionrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### SkillVersionRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| created_by | string | Account id that published it | Yes |
| id | string |  | Yes |
| publish_note | string |  | Yes |
| version_name | string |  | Yes |
| version_number | integer |  | Yes |

#### StepAccountResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| account | string | Its name; null when the step uses the workspace's default | Yes |
| node_id | string |  | Yes |

#### StepCredentialPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credential_id | string | From describe.tool_provider, for the step's own provider; null for the workspace's default | Yes |

#### StepSubscriptionPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| subscription_id | string | From get.trigger_provider.subscription, for the step's own provider | Yes |

#### StringListSource

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| selector | [ string ] | Variable reference path when `type` is `variable`. | No |
| type | [ValueSourceType](#valuesourcetype) | Origin of the options. `constant` means `value` lists the options literally; `variable` means `selector` points to an `array[string]` workflow variable that provides them. | Yes |
| value | [ string ] | Literal option list when `type` is `constant`. | No |

#### StringSource

Default configuration for form inputs.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| selector | [ string ] |  | No |
| type | [ValueSourceType](#valuesourcetype) |  | Yes |
| value | string |  | No |

#### SubjectType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| SubjectType | string, <br>**Available values:** "account", "external_sso", "resource_access" |  |  |

#### SupportedAppType

App types you can list and filter by.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| SupportedAppType | string, <br>**Available values:** "advanced-chat", "agent-chat", "chat", "completion", "workflow" | App types you can list and filter by. |  |

#### TaskStopResponse

200 body for POST /apps/<id>/runs/<run_id>:stop and POST /apps/<id>/tasks/<task_id>:stop.
The handlers always return {"result": "success"}, so `result` is required (no default) — the generated contract
types it as a required `'success'` rather than an optional field.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| result | string |  | Yes |

#### ToolApiEntity

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| author | string |  | Yes |
| description | [I18nObject](#i18nobject) |  | Yes |
| label | [I18nObject](#i18nobject) |  | Yes |
| labels | [ string ] |  | No |
| name | string |  | Yes |
| output_schema | object |  | No |
| parameters | [ [ToolParameter](#toolparameter) ] |  | No |

#### ToolBriefRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| configured | boolean | Ready to use: needs no credential, or the workspace has one. MCP: authorize or refresh in the console | Yes |
| description | string |  | Yes |
| label | string |  | Yes |
| name | string |  | Yes |
| provider | string |  | Yes |
| provider_label | string |  | Yes |
| provider_type | string |  | Yes |

#### ToolCredentialCreatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. | Yes |
| name | string |  | No |

#### ToolCredentialUpdatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Secret values, keyed by the field names in credential_form of the describe op. Send [__HIDDEN__] for a secret you keep unchanged. | Yes |
| name | string |  | No |

#### ToolDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| configured | boolean | Ready to use: needs no credential, or the workspace has one. MCP: authorize or refresh in the console | Yes |
| description | string |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| inputs | [ [ToolInputRow](#toolinputrow) ] |  | Yes |
| label | string |  | Yes |
| name | string |  | Yes |
| outputs | [ [ToolOutputRow](#tooloutputrow) ] |  | Yes |
| provider | string |  | Yes |
| provider_label | string |  | Yes |
| provider_type | string |  | Yes |
| step | [ToolStep](#toolstep) | Use as the tool step's data. Set every null value: the tool needs it. An optional input left out keeps the tool's own behavior. Pass an earlier step's output as {type: mixed, value: "{{#step.name#}}"} or {type: variable, value: [step, name]} | Yes |

#### ToolEmojiIcon

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| background | string |  | Yes |
| content | string |  | Yes |

#### ToolInputPlace

The part of a tool step an input is written in. Inputs of any other form are fixed when the tool is added.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ToolInputPlace | string, <br>**Available values:** "tool_configurations", "tool_parameters" | The part of a tool step an input is written in. Inputs of any other form are fixed when the tool is added. |  |

#### ToolInputRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| default |  |  | Yes |
| description | string |  | Yes |
| label | string |  | Yes |
| max | number |  | Yes |
| min | number |  | Yes |
| name | string |  | Yes |
| options | [ string ] |  | Yes |
| required | boolean |  | Yes |
| set_in | [ToolInputPlace](#toolinputplace) | The part of `step` this input is written in | Yes |
| type | string |  | Yes |

#### ToolInputType

Binding modes for persisted tool input values.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ToolInputType | string, <br>**Available values:** "constant", "mixed", "variable" | Binding modes for persisted tool input values. |  |

#### ToolInputValue

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| type | [ToolInputType](#toolinputtype) |  | No |
| value |  |  | No |

#### ToolListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| brief | boolean | Only names, a one-line description and whether each is ready; describe.tool gives the rest | No |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |
| provider | string | Only this provider's tools; its id, or its short name such as tavily | No |
| provider_type | [ToolSource](#toolsource) | Only tools of this provider type | No |
| query | string | Words to match in the tool name or label, or the provider id or label | No |

#### ToolListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [ToolRow](#toolrow)<br>[ToolBriefRow](#toolbriefrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### ToolNodeTemplate

A tool node's data with every value as {type, value}.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| plugin_id | string |  | Yes |
| plugin_unique_identifier | string |  | Yes |
| provider_id | string |  | Yes |
| provider_name | string |  | Yes |
| provider_type | string |  | Yes |
| title | string |  | Yes |
| tool_configurations | object |  | Yes |
| tool_label | string |  | Yes |
| tool_name | string |  | Yes |
| tool_node_version | string, <br>**Default:** 2 |  | No |
| tool_parameters | object |  | Yes |
| type | string, <br>**Default:** tool |  | No |

#### ToolOutputRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| name | string | Read it from a later step as [step id, name] | Yes |
| schema | object | Null when the tool does not describe it | Yes |
| type | string |  | Yes |

#### ToolParameter

Tool-specific parameter declaration and invocation-value normalization.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| auto_generate | [PluginParameterAutoGenerate](#pluginparameterautogenerate) |  | No |
| default | number<br>integer<br>string<br>boolean<br>[ object ]<br>object |  | No |
| form | [ToolParameterForm](#toolparameterform) | The form of the parameter, schema/form/llm | Yes |
| human_description | [I18nObject](#i18nobject) | The description presented to the user | No |
| input_schema | object |  | No |
| label | [I18nObject](#i18nobject) | The label presented to the user | Yes |
| llm_description | string |  | No |
| max | number<br>integer |  | No |
| min | number<br>integer |  | No |
| multiple | boolean | Whether the parameter is multiple select, only valid for select or dynamic-select type | No |
| name | string | The name of the parameter | Yes |
| options | [ [PluginParameterOption](#pluginparameteroption) ] |  | No |
| placeholder | [I18nObject](#i18nobject) | The placeholder presented to the user | No |
| precision | integer |  | No |
| required | boolean |  | No |
| scope | string |  | No |
| show_on | [ [PluginParameterShowOnCondition](#pluginparametershowoncondition) ] | If non-empty, this parameter is visible only when sibling values match every condition | No |
| template | [PluginParameterTemplate](#pluginparametertemplate) |  | No |
| type | [ToolParameterType](#toolparametertype) | The type of the parameter | Yes |

#### ToolParameterForm

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ToolParameterForm | string, <br>**Available values:** "form", "llm", "schema" |  |  |

#### ToolParameterRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| default |  |  | Yes |
| form | string | llm: goes in tool_parameters; form: goes in tool_configurations; schema: fixed | Yes |
| label | string |  | Yes |
| llm_description | string |  | Yes |
| max | number |  | Yes |
| min | number |  | Yes |
| name | string |  | Yes |
| options | [ string ] |  | Yes |
| required | boolean |  | Yes |
| type | string |  | Yes |

#### ToolParameterType

removes TOOLS_SELECTOR from PluginParameterType

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ToolParameterType | string, <br>**Available values:** "any", "app-selector", "array", "boolean", "checkbox", "date", "date-range", "dynamic-select", "file", "files", "model-selector", "number", "object", "secret-input", "select", "string", "system-files" | removes TOOLS_SELECTOR from PluginParameterType |  |

#### ToolProviderDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| configured | boolean | Ready to use: needs no credential, or the workspace has one | Yes |
| credential_form | [ [CredentialFormField](#credentialformfield) ] | Fields of an api-key credential | Yes |
| credential_types | [ string ] | api-key can be set here; oauth2 needs the console | Yes |
| credentials | [ [CredentialRef](#credentialref) ] |  | Yes |
| default_credential | [CredentialRef](#credentialref) |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| label | string |  | Yes |
| provider | string | Tool provider id such as langgenius/tavily/tavily | Yes |

#### ToolProviderRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| configured | boolean | Ready to use: needs no credential, or the workspace has one | Yes |
| credential_types | [ string ] | api-key can be set here; oauth2 needs the console | Yes |
| label | string |  | Yes |
| provider | string | Tool provider id such as langgenius/tavily/tavily | Yes |

#### ToolRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| configured | boolean | Ready to use: needs no credential, or the workspace has one. MCP: authorize or refresh in the console | Yes |
| description | string |  | Yes |
| label | string |  | Yes |
| name | string |  | Yes |
| node_data | [ToolNodeTemplate](#toolnodetemplate) | Use as the tool node's data; fill every null value; pass upstream values as {type: mixed, value: "{{#node.var#}}"} or {type: variable, value: [node, var]} | Yes |
| parameters | [ [ToolParameterRow](#toolparameterrow) ] |  | Yes |
| provider | string |  | Yes |
| provider_label | string |  | Yes |
| provider_type | string |  | Yes |

#### ToolSource

Tool provider types a workflow tool node can call; values match the node's provider_type.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ToolSource | string, <br>**Available values:** "api", "builtin", "mcp", "workflow" | Tool provider types a workflow tool node can call; values match the node's provider_type. |  |

#### ToolStep

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| output_schema | object |  | Yes |
| plugin_id | string |  | Yes |
| plugin_unique_identifier | string |  | Yes |
| provider_id | string |  | Yes |
| provider_name | string |  | Yes |
| provider_type | string |  | Yes |
| title | string |  | Yes |
| tool_configurations | object |  | Yes |
| tool_label | string |  | Yes |
| tool_name | string |  | Yes |
| tool_node_version | string, <br>**Default:** 2 |  | No |
| tool_parameters | object |  | Yes |
| type | string, <br>**Default:** tool |  | No |

#### TriggerApiKeySubscriptionCreatePayload

API-key subscription: Dify registers the remote webhook with the provider using these credentials.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | Values for the provider's credential_form (e.g. api_key). | Yes |
| name | string | Display name for this trigger subscription. | Yes |
| parameters | object | Values for the provider's parameter_form, used when registering the remote webhook. | No |
| verify | boolean, <br>**Default:** true | Verify the credentials with the provider before creating the subscription. | No |

#### TriggerEventRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| label | string |  | Yes |
| name | string |  | Yes |

#### TriggerProviderDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credential_form | [ [CredentialFormField](#credentialformfield) ] |  | No |
| description | string |  | Yes |
| events | [ [TriggerEventRow](#triggereventrow) ] |  | No |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| label | string |  | Yes |
| parameter_form | [ [CredentialFormField](#credentialformfield) ] |  | No |
| plugin_id | string |  | No |
| plugin_unique_identifier | string |  | No |
| provider | string |  | Yes |
| subscription_form | [ [CredentialFormField](#credentialformfield) ] |  | No |
| subscriptions | [ [TriggerSubscriptionRow](#triggersubscriptionrow) ] |  | No |
| supported_creation_methods | [ string ] |  | No |

#### TriggerProviderListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [TriggerProviderRow](#triggerproviderrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### TriggerProviderRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| event_count | integer |  | No |
| label | string |  | Yes |
| plugin_id | string |  | No |
| plugin_unique_identifier | string |  | No |
| provider | string |  | Yes |
| supported_creation_methods | [ string ] |  | No |

#### TriggerSubscriptionCreatePayload

Manual subscription: the caller supplies the provider's subscription properties.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| name | string | Display name for this trigger subscription. | Yes |
| properties | object | Values for the provider's subscription_form (e.g. verification token, encrypt key, app id). | No |

#### TriggerSubscriptionListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [TriggerSubscriptionRow](#triggersubscriptionrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### TriggerSubscriptionRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credential_type | string |  | Yes |
| credentials | object |  | No |
| endpoint | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |
| parameters | object |  | No |
| properties | object |  | No |
| provider | string |  | Yes |
| workflows_in_use | integer |  | No |

#### TriggerSubscriptionUpdatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| credentials | object | API-key subscriptions only. Replaces the credentials and re-registers the remote webhook; a value of [__HIDDEN__] keeps the stored secret. | No |
| name | string | New display name for the subscription. | No |
| parameters | object | API-key subscriptions only. Replaces the parameters and re-registers the remote webhook. | No |
| properties | object | Manual subscriptions only. Keys to change; keys left out keep their stored values. A value of [__HIDDEN__] also keeps the stored value. | No |

#### UsageInfo

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| completion_tokens | integer |  | No |
| prompt_tokens | integer |  | No |
| total_tokens | integer |  | No |

#### UserActionConfig

User action configuration.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| button_style | [ButtonStyle](#buttonstyle) |  | No |
| id | string |  | Yes |
| title | string |  | Yes |

#### ValueSourceType

ValueSourceType records whether the value comes from a static setting
in form definition, or a variable while the workflow is running.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| ValueSourceType | string, <br>**Available values:** "constant", "variable" | ValueSourceType records whether the value comes from a static setting in form definition, or a variable while the workflow is running. |  |

#### VersionListQuery

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| named_only | boolean | Only versions that have a name | No |
| page | integer, <br>**Default:** 1 |  | No |

#### VersionListResponse

Page of published versions, newest first; there is no total, `hints` carries the next page.

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [VersionRow](#versionrow) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |

#### VersionRow

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | Yes |
| created_by | string |  | No |
| current | boolean |  | No |
| id | string |  | Yes |
| marked_comment | string |  | Yes |
| marked_name | string |  | Yes |

#### WebApp

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| copyright | string |  | No |
| custom_disclaimer | string |  | No |
| default_language | string |  | No |
| description | string |  | No |
| enabled | boolean |  | Yes |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| privacy_policy | string |  | No |
| title | string |  | No |
| url | string |  | No |

#### WebAppAccess

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_mode | string |  | Yes |
| groups | [ [WebAppAccessGroup](#webappaccessgroup) ] | Groups a private app lets in; a person picks them in Dify | No |
| members | [ [WebAppAccessMember](#webappaccessmember) ] | Who a private app lets in, one by one | No |

#### WebAppAccessGroup

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| name | string |  | Yes |
| size | integer |  | Yes |

#### WebAppAccessMember

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| email | string |  | Yes |
| id | string |  | Yes |
| name | string |  | Yes |

#### WebAppAccessMode

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| WebAppAccessMode | string, <br>**Available values:** "private", "private_all", "public", "sso_verified" |  |  |

#### WebAppAccessPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_mode | [WebAppAccessMode](#webappaccessmode) | private lets in only the people and groups picked for the app | Yes |
| group_ids | [ string ] | With private: every group let in, by id. One left out loses access | No |
| member_ids | [ string ] | With private: every person let in by name, by id. One left out loses access | No |

#### WebAppAccessResult

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_mode | string |  | Yes |

#### WebAppPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| copyright | string | Footer copyright text | No |
| custom_disclaimer | string | Disclaimer shown on the page | No |
| default_language | string | Language code, e.g. en-US | No |
| description | string | Page description | No |
| enabled | boolean | Turn the web app on or off | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| privacy_policy | string | Privacy policy URL | No |
| title | string | Page title | No |

#### WebAppToken

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| url | string |  | No |

#### WorkflowDiff

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| edges_added | [ string ] |  | Yes |
| edges_removed | [ string ] |  | Yes |
| env_added | [ string ] |  | Yes |
| env_removed | [ string ] |  | Yes |
| features_changed | boolean |  | Yes |
| nodes_added | [ [NodeChange](#nodechange) ] |  | Yes |
| nodes_changed | [ [NodeChange](#nodechange) ] |  | Yes |
| nodes_removed | [ [NodeChange](#nodechange) ] |  | Yes |
| published | boolean | false when the app was never published; then everything counts as added | Yes |

#### WorkflowNotActiveError

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| WorkflowNotActiveError |  |  |  |

#### WorkflowRunData

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | No |
| elapsed_time | number |  | No |
| error | string |  | No |
| finished_at | integer |  | No |
| id | string |  | Yes |
| outputs | object |  | No |
| status | string |  | Yes |
| total_steps | integer |  | No |
| total_tokens | integer |  | No |
| workflow_id | string |  | Yes |

#### WorkflowRunDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | No |
| created_by_account | [SimpleAccountResponse](#simpleaccountresponse) |  | No |
| created_by_end_user | [SimpleEndUser](#simpleenduser) |  | No |
| created_by_role | string |  | No |
| elapsed_time | number |  | No |
| error | string |  | No |
| exceptions_count | integer |  | No |
| finished_at | integer |  | No |
| graph |  |  | Yes |
| id | string |  | Yes |
| inputs |  |  | Yes |
| outputs |  |  | Yes |
| status | string |  | No |
| total_steps | integer |  | No |
| total_tokens | integer |  | No |
| version | string |  | No |

#### WorkflowRunForListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | No |
| created_by_account | [SimpleAccountResponse](#simpleaccountresponse) |  | No |
| elapsed_time | number |  | No |
| exceptions_count | integer |  | No |
| finished_at | integer |  | No |
| id | string |  | Yes |
| retry_index | integer |  | No |
| status | string |  | No |
| total_steps | integer |  | No |
| total_tokens | integer |  | No |
| version | string |  | No |

#### WorkflowRunNodeExecutionListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [WorkflowRunNodeExecutionResponse](#workflowrunnodeexecutionresponse) ] |  | Yes |

#### WorkflowRunNodeExecutionResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | integer |  | No |
| created_by_account | [SimpleAccountResponse](#simpleaccountresponse) |  | No |
| created_by_end_user | [SimpleEndUser](#simpleenduser) |  | No |
| created_by_role | string |  | No |
| elapsed_time | number |  | No |
| error | string |  | No |
| execution_metadata |  |  | No |
| extras |  |  | No |
| finished_at | integer |  | No |
| id | string |  | Yes |
| index | integer |  | No |
| inputs |  |  | No |
| inputs_truncated | boolean |  | No |
| node_id | string |  | No |
| node_type | string |  | No |
| outputs |  |  | No |
| outputs_truncated | boolean |  | No |
| predecessor_node_id | string |  | No |
| process_data |  |  | No |
| process_data_truncated | boolean |  | No |
| retry_index | integer |  | No |
| status | string |  | No |
| title | string |  | No |

#### WorkflowRunPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| attachments | [ string ] | Files attached to the run itself (the app's `sys.files`), not to a variable | No |
| files | object | Files keyed by the app's file variable name; each becomes that variable's value. Give a list for a file-list variable | No |
| inputs | object | Variables declared by the app. The exact shape is per app: read `input_schema` from describe.console_app, or describe.roster_agent for a standalone Agent. A file variable takes a Dify file mapping (remote url or upload id) here, or a local path in `files`, not both. | No |
| workflow_id | string | Pin a published workflow version | No |
| workspace_id | string | Workspace that owns the app | No |

#### WorkflowToolCreatePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| icon | [ToolEmojiIcon](#toolemojiicon) | Emoji tile the workspace shows for the tool | Yes |
| label | string |  | Yes |
| labels | [ string ] |  | No |
| name | string |  | Yes |
| parameters | [ [WorkflowToolParameterConfiguration](#workflowtoolparameterconfiguration) ] |  | No |
| privacy_policy | string |  | No |
| workflow_app_id | string | The workflow app to publish as a tool | Yes |

#### WorkflowToolParameterConfiguration

Workflow tool configuration

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string | The description of the parameter | Yes |
| form | [ToolParameterForm](#toolparameterform) | The form of the parameter | Yes |
| name | string | The name of the parameter | Yes |

#### WorkflowToolResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| icon | [ToolEmojiIcon](#toolemojiicon) |  | Yes |
| label | string |  | Yes |
| name | string |  | Yes |
| output_schema | object |  | Yes |
| parameters | [ [WorkflowToolParameterConfiguration](#workflowtoolparameterconfiguration) ] |  | Yes |
| privacy_policy | string |  | Yes |
| synced | boolean | False once the app's published workflow moved past this tool's version | Yes |
| tool | [ToolApiEntity](#toolapientity) |  | Yes |
| workflow_app_id | string |  | Yes |
| workflow_tool_id | string |  | Yes |

#### WorkflowToolSetPayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| description | string |  | Yes |
| icon | [ToolEmojiIcon](#toolemojiicon) | Emoji tile the workspace shows for the tool | Yes |
| label | string |  | Yes |
| labels | [ string ] |  | No |
| name | string |  | Yes |
| parameters | [ [WorkflowToolParameterConfiguration](#workflowtoolparameterconfiguration) ] |  | No |
| privacy_policy | string |  | No |

#### WorkflowWebApp

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| access_token | string |  | No |
| app_base_url | string |  | Yes |
| copyright | string |  | No |
| custom_disclaimer | string |  | No |
| default_language | string |  | No |
| description | string |  | No |
| enabled | boolean |  | Yes |
| icon | string |  | No |
| icon_background | string |  | No |
| icon_type | string |  | No |
| privacy_policy | string |  | No |
| show_workflow_steps | boolean |  | No |
| title | string |  | No |
| url | string |  | No |

#### WorkflowWebAppPatch

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| copyright | string | Footer copyright text | No |
| custom_disclaimer | string | Disclaimer shown on the page | No |
| default_language | string | Language code, e.g. en-US | No |
| description | string | Page description | No |
| enabled | boolean | Turn the web app on or off | No |
| icon | string | Emoji, file id or URL, per icon_type | No |
| icon_background | string | Background colour for an emoji icon | No |
| icon_type | string, <br>**Available values:** "emoji", "image", "link" | emoji, image or link | No |
| privacy_policy | string | Privacy policy URL | No |
| show_workflow_steps | boolean | Show each node step to users | No |
| title | string | Page title | No |

#### WorkspaceDetailResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| created_at | string |  | No |
| id | string |  | Yes |
| name | string |  | Yes |
| role | string |  | Yes |
| status | string |  | Yes |

#### WorkspaceListQuery

Strict (extra='forbid').

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| limit | integer, <br>**Default:** 20 |  | No |
| page | integer, <br>**Default:** 1 |  | No |

#### WorkspaceListResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| data | [ [WorkspaceSummaryResponse](#workspacesummaryresponse) ] |  | Yes |
| has_more | boolean |  | Yes |
| hints | [ [Hint](#hint) ] | Next steps the caller can take | No |
| limit | integer |  | Yes |
| page | integer |  | Yes |
| total | integer |  | Yes |

#### WorkspacePayload

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| name | string |  | Yes |
| role | string |  | Yes |

#### WorkspaceSummaryResponse

| Name | Type | Description | Required |
| ---- | ---- | ----------- | -------- |
| id | string |  | Yes |
| name | string |  | Yes |
| role | string |  | Yes |
| status | string |  | Yes |
