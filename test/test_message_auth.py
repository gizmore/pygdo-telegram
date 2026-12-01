import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from gdo.telegram.connector.Telegram import Telegram


class TelegramMessageAuthTest(unittest.IsolatedAsyncioTestCase):
    async def test_trigger_discovery_uses_the_current_chat_and_bypasses_dispatch(self):
        for chat_type, is_bot, sender_chat, edited, expected in (
            ('supergroup', False, None, False, '!'),
            ('private', False, None, False, '.'),
            ('supergroup', True, None, False, None),
            ('supergroup', False, object(), False, None),
            ('supergroup', False, None, True, None),
        ):
            with self.subTest(chat_type=chat_type, is_bot=is_bot, sender_chat=sender_chat, edited=edited):
                connector = Telegram()
                connector.get_or_create_dog = AsyncMock()
                connector._server = MagicMock()
                connector._server.get_trigger.return_value = '.'
                channel = connector._server.get_or_create_channel.return_value
                channel.get_trigger.return_value = '!'
                channel.on_user_joined = AsyncMock()
                user = MagicMock()
                user.get_setting_value.return_value = False
                connector._server.get_or_create_user = AsyncMock(return_value=user)
                connector._server.on_user_joined = AsyncMock()
                chat = SimpleNamespace(type=chat_type, id=123, title='Testing', _bot=object())
                sender = SimpleNamespace(id=12, username='Alice', is_bot=is_bot)
                raw = SimpleNamespace(chat=chat, from_user=sender, photo=[], document=None,
                                      sender_chat=sender_chat, text=' TrIgGeRs ', message_id=42,
                                      migrate_to_chat_id=None, migrate_from_chat_id=None)
                update = SimpleNamespace(edited_message=raw if edited else None,
                                         message=None if edited else raw)
                send = AsyncMock()
                context = SimpleNamespace(bot=SimpleNamespace(first_name='Dog', send_message=send))
                with patch('gdo.base.Application.Application.EVENTS', create=True) as events, \
                        patch('gdo.core.GDO_Session.GDO_Session.for_user'), \
                        patch('gdo.base.Application.Application.tick'), \
                        patch('gdo.base.Application.Application.mode'), \
                        patch('gdo.base.Application.Application.get_mode'), \
                        patch('gdo.base.Application.Application.fresh_page'), \
                        patch('gdo.base.Application.Application.set_current_user'), \
                        patch('gdo.telegram.connector.Telegram.Logger.debug'):
                    events.publish = AsyncMock()
                    await connector.handle_telegram_message(update, context)
                    events.publish.assert_not_awaited()
                connector._server.on_user_joined.assert_not_awaited()
                channel.on_user_joined.assert_not_awaited()
                if expected is None:
                    send.assert_not_awaited()
                else:
                    send.assert_awaited_once()
                    self.assertEqual(123, send.await_args.kwargs['chat_id'])
                    self.assertEqual(f'Dog: {expected}', send.await_args.kwargs['text'])
                    self.assertEqual(42, send.await_args.kwargs['reply_parameters'].message_id)

    async def test_sender_authentication_is_per_message_and_rejects_anonymous(self):
        for sender_chat, sender_id in ((None, 123), (object(), 123), (None, True), (None, 0)):
            with self.subTest(sender_chat=sender_chat, sender_id=sender_id):
                connector = Telegram()
                connector.get_or_create_dog = AsyncMock()
                connector._server = MagicMock()
                user = MagicMock()
                user.get_displayname.return_value = 'Alice'
                connector._server.get_or_create_user = AsyncMock(return_value=user)
                connector._server.on_user_joined = AsyncMock()
                sender = SimpleNamespace(id=sender_id, username='Alice', full_name='Alice', is_bot=False)
                chat = SimpleNamespace(type='private', _bot=MagicMock(), id=123)
                raw = SimpleNamespace(chat=chat, from_user=sender, sender_chat=sender_chat,
                                      photo=[], document=None, text='show me triggers',
                                      migrate_to_chat_id=None, migrate_from_chat_id=None)
                update = SimpleNamespace(edited_message=None, message=raw)
                message = MagicMock()
                message.execute = AsyncMock()
                with patch('gdo.telegram.connector.Telegram.Message', return_value=message), \
                        patch('gdo.telegram.connector.Telegram.Application.tick'), \
                        patch('gdo.telegram.connector.Telegram.Application.mode'), \
                        patch('gdo.telegram.connector.Telegram.Application.set_current_user'), \
                        patch('gdo.telegram.connector.Telegram.Logger.debug'):
                    await connector.handle_telegram_message(update, MagicMock())
                message.platform_identity.assert_called_once_with(sender_id, trusted=sender_chat is None)
                message.execute.assert_awaited_once()

    async def test_senderless_message_is_ignored(self):
        connector = Telegram()
        connector.get_or_create_dog = AsyncMock()
        connector._server = MagicMock()
        raw = SimpleNamespace(chat=SimpleNamespace(_bot=MagicMock()), from_user=None,
                              migrate_to_chat_id=None, migrate_from_chat_id=None)
        with patch('gdo.telegram.connector.Telegram.Application.tick'), \
                patch('gdo.telegram.connector.Telegram.Application.mode'):
            await connector.handle_telegram_message(SimpleNamespace(edited_message=None, message=raw), MagicMock())
        connector._server.get_or_create_user.assert_not_called()
