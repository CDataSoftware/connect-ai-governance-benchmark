# As-built records (live build, 2026-11-05 and 2026-11-06)

What was actually built for the live Part 2 study, for anyone rebuilding it and comparing. These are
copies of the rendered build files, with three changes:

- **System names replaced.** The CRM's and the ITSM system's schemas appear as `CRM_SCHEMA` and
  `ITSM_SCHEMA`. Substitute your own connection's schema names. The CRM's query tool and its query
  language are described, not named.
- **No credentials, URLs, account ids or e-mail addresses.** Where the build needs one, it appears
  as a placeholder named after its `.env` variable, for example `<GW_CRM_MCP_URL>`.
- **The gateway manifests leave out each tool's own description.** The gateway adds rung 2's
  context after the description the source server already provides, and that text belongs to the
  server. The descriptions the models actually received are saved per endpoint under
  `results/live_gateway/surfaces/` once that study runs.

| File | What it is | How it was used |
|---|---|---|
| `browser_build.md` | Step-by-step UI build of the rung 3 to 5 virtual schemas and custom tools in the toolkit workspace | Followed in the Connect AI web UI ([`../toolkits.md`](../toolkits.md)) |
| `derived_views.sql` | The two derived views (account health score, usage trend) as built on the live connections | Pasted into Connect AI |
| `tools.sql` | Each custom tool's SQL as built | Pasted into Connect AI |
| `context/` | The 10 context entries for rung 2 on Connect AI | Loaded as the workspace's context |
| `gateway_context/` | Rung 2's context for the commercial MCP gateway, one file per system | Appended to each system's main query tool description |
| `gateway_manifests.json` | The 14 gateway servers: 8 source servers and one read and one write virtual server per rung | Sent to the gateway's API by [`../live/gateway_build.py`](../live/gateway_build.py) |

The originals are in `setup/live/build/`, which is gitignored because it names the source systems.
`render.py` regenerates the derived views, tool SQL and context entries; `gateway_build.py` regenerates
the gateway context; `browser_build.md` was written by hand for the UI build.
