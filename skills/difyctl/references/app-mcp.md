# Use one app as an MCP tool

Read this when the human wants an agent to call one of their published apps as a tool. Every app except a standalone Agent can be its own MCP server; for that one, use `run.roster_agent`. These are not the `dify_*` tools, which operate Dify itself.

## Contents

- [Turn it on](#turn-it-on)
- [Keep the address secret](#keep-the-address-secret)
- [Name the app in English](#name-the-app-in-english)
- [Add it and test it](#add-it-and-test-it)

## Turn it on

1. Publish the app.
2. Ask the human before you turn the server on. Then describe the tool and each input. Say when to use the app: the agent reads it to decide when to call the tool.

   ```bash
   difyctl set console_app mcp_server --app-id <app_id> --enabled --description "<when to use it>" --parameters '{"<input>": "<what to put in it>"}' --json
   ```

   `--enabled=false` turns it off again. What you leave out stays as it is.

3. difyctl never shows the address. The human copies the **Server URL** (`https://<host>/mcp/server/<code>/mcp`) from the **MCP Server** card on the app's **Access Point** page in the Dify console. On servers without that page, it is on the app's **Overview** page.

If the human can't do this now, stop there. Don't build a substitute, such as a script or a local MCP server that calls the app through difyctl or an API key. It would run on the human's own login and break when that login ends.

## Keep the address secret

Anyone with the URL can use the app, so treat it like a password. Never ask for it in the chat, print it, or write it into a project file. If it ends up in the chat, tell the human to regenerate it on the card and connect with the new one; the old one stops working.

## Name the app in English

The tool takes the app's name, and many agents replace non-Latin characters with underscores. When the name isn't English, suggest an English one before the server is turned on, and keep the original name in the description.

## Add it and test it

The human adds the URL to their agent as a streamable HTTP MCP server, in the way that agent documents. Then call the tool once with a real input and show the result. Calling the app another way doesn't test the connection.

- `Server Not Found`: the MCP server is off, or the URL was regenerated. Get the current URL from the card.
- `App is unavailable`: publish the app.
- Input errors: the inputs are the app's start variables; a Chatflow also takes `query`.
- The app's own run failed: the connection works. Fix the app.
