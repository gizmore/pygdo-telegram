# pygdo-telegram
Telegram connector for the pygdo system.

Send `triggers` by itself to discover this Dog's command prefix without knowing
it first. Each Dog running this connector replies to the original message with
its own prefix: the group's prefix in a group, or the Telegram server prefix in
a direct chat. The lookup is case-insensitive, ignores surrounding whitespace,
and runs in the connector without involving the AI. Only new messages from
users (not bots or anonymous senders) trigger a reply.
