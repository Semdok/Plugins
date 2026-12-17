# Semdok Freefall

Plugin for Semdok Harness 1.2.8 and later. It connects [Freefall](https://github.com/walidboulanouar/freefall), an open-source voice and screen agent, through Freefall's MCP server. Freefall plans with your Semdok models, so it uses your Semdok API key and needs no other account.

Once connected, the agent in Semdok can look at your screen, ask Freefall to plan or do a task in another app, point at things, and stop it at once. Its tools appear as `mcp__freefall__freefall_*`, next to this plugin's `freefall_setup` tool.

## Install

1. Install Freefall itself.
   - **Windows (preview):** download the MSI from [Freefall's releases](https://github.com/walidboulanouar/freefall/releases) and run it. Windows asks for administrator approval, and SmartScreen may warn because the installer is not signed yet. The installer is built for x64 PCs; Windows on ARM runs it through emulation.
   - **macOS 14 or later on Apple silicon:** use the one-line installer or the DMG from the Freefall README.
2. In Semdok Harness, open the plugin market, find **Freefall** and install it. Restart Semdok and open a new chat.
3. Ask Semdok "Is Freefall connected?" It calls `freefall_setup` and tells you what it found.

Freefall needs your Semdok API key (More > Add Semdok API key). The plugin passes it to Freefall when it starts; the key is never written to a settings file or shown in the chat.

## Use it

- "Use Freefall in dry-run mode to show how you would open the Downloads folder." Freefall plans on your real screen and shows where it would click, without clicking.
- "Ask Freefall to guide me to the display settings." Guide mode explains and points, and never acts.
- "Have Freefall rename the newest file on my desktop to notes.txt." Background mode does the task. Semdok asks for your approval first.

Every call that can click, type or change Freefall's mode asks for your approval. Press **Esc twice** to stop Freefall at once, or ask Semdok to stop it.

Freefall's MCP server drives the Freefall app. When the app is not running, Freefall can only look at the screen and plan (dry-run). Start the Freefall app for Background, Drive and Guide.

## Settings

In cordis.patch.yml, or in your profile's override of this plugin's row:

| Setting | Default | Meaning |
|---|---|---|
| `command` | empty | Full path of a `freefall` program. Empty finds the Windows install in Program Files\Freefall, then `freefall` on PATH. |
| `args` | `[]` | Arguments placed before `mcp`. |
| `model` | `auto/claude-sonnet` | Freefall's planner. It reads screenshots, so use a model that sees images. |
| `decider` | `local` | Freefall's quick yes/no checks: `local` (offline rules, no model calls) or `structured:openai-compatible:<model>`. |
| `baseURL`, `apiKeyEnv` | Semdok | The OpenAI-compatible endpoint and the saved key it uses. |

## Privacy

Freefall sends screenshots of your screen and your task text to the planner model, which with this plugin is your Semdok account. Close or hide anything private before a task. Freefall can hide apps from capture: see its README.

## Remove

Uninstall the plugin from the plugin market. Uninstall Freefall separately from Windows Settings > Apps.
