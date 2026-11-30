# pygdo-telegram
Telegram connector for the pygdo system.

## Private phone replies

To enable the optional local bridge, configure the Dog process with
`PYGDO_TELEGRAM_REPLY_SCRIPT` (absolute path to a trusted Python script) and
`PYGDO_TELEGRAM_REPLY_USER_ID` (the permitted Telegram user's numeric ID).
Both settings are required. Ordinary connector operation needs neither.

For an original text reply in that user's private chat, the connector passes
JSON on stdin containing the sender and chat IDs, chat type, reply target ID,
text, and forwarded/edited flags. The script must verify that the reply target
belongs to an outstanding phone request. Return JSON with `handled: false`
to continue normal message processing. With `handled: true`, return
`accepted` for a phone reply, `kind: "callback_approval"` and `approved` for
a callback decision, or `reason: "approval_word"` to request clarification.
The connector waits up to three seconds. Unhandled replies and bridge failures
continue through normal Telegram processing.

Ordinary incoming messages carry their original bot, chat, message and update
IDs in `Message._telegram_origin`.
