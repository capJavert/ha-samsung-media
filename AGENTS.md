# Samsung Media Local

This is a draft Home Assistant integration, initially for Samsung soundbars
with the HTTPS JSON-RPC API on port 1516. TV integration is future work.

- Never contact devices or install into Home Assistant without authorization.
- Ask before volume, input, mute, power, app launches or other device actions.
- Never print credentials, raw device responses, personal email addresses or MACs.
- Keep runtime dependencies empty: reuse Home Assistant's HTTP client and schema library.
- Before adding any development dependency, verify its exact release and every
  transitive release are at least 14 days old. Pin exact versions. No exceptions.
- Run `python3.14 -m unittest discover -s tests -v`; it requires no packages or network.
- Do not change existing integrations, automations or dashboards without approval.
- Back up existing files in ignored `ha-tools/backups/` before changes.
- Do not commit, push, tag, publish, or bump the manifest version unless asked.
