import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.error import ChatMigrated
from gdo.telegram.connector.Telegram import Telegram


class GroupMigrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_send_without_application_reports_disconnected(self):
        connector = Telegram()
        with self.assertRaisesRegex(RuntimeError, 'Telegram is disconnected'):
            await connector.send_to_chat('123', 'test', None)

    async def test_send_migrates_without_retry(self):
        connector = Telegram()
        old = MagicMock()
        connector._server = MagicMock()
        connector._server._channels = {'-1': old}
        connector._server.get_channel_by_name.side_effect = [old, None]
        send = AsyncMock(side_effect=ChatMigrated(-100123))
        connector._application = SimpleNamespace(bot=SimpleNamespace(send_message=send))
        with patch('gdo.telegram.connector.Telegram.Logger.message') as log:
            with self.assertRaises(ChatMigrated):
                await connector.send_to_chat('-1', 'test', None)
        old.save_val.assert_called_once_with('chan_name', '-100123')
        self.assertEqual({'-100123': old}, connector._server._channels)
        send.assert_awaited_once()
        log.assert_called_once()

    def test_existing_new_channel_is_not_overwritten(self):
        connector = Telegram()
        old, new = MagicMock(), MagicMock()
        old.get_id.return_value, new.get_id.return_value = '1', '2'
        connector._server = MagicMock()
        connector._server.get_channel_by_name.side_effect = [old, new]
        with patch('gdo.telegram.connector.Telegram.Logger.warning') as log:
            self.assertFalse(connector.migrate_group_id('-1', '-100123'))
        old.save_val.assert_not_called()
        log.assert_called_once()

    async def test_incoming_migration_service_message(self):
        connector = Telegram()
        connector.migrate_group_id = MagicMock()
        msg = SimpleNamespace(chat=SimpleNamespace(id=-1), migrate_to_chat_id=-100123,
                              migrate_from_chat_id=None)
        update = SimpleNamespace(edited_message=None, message=msg)
        with patch('gdo.telegram.connector.Telegram.Application.tick'), \
             patch('gdo.telegram.connector.Telegram.Application.mode'):
            await connector.handle_telegram_message(update, None)
        connector.migrate_group_id.assert_called_once_with(-1, -100123)
