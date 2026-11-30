import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gdo.telegram.connector.Telegram import Telegram


class PrivateReplyTest(unittest.IsolatedAsyncioTestCase):
    async def test_private_reply_sent_once_and_foreign_chats_excluded(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "reply.py"
            script.write_text(
                "import sys, json\n"
                "data = json.load(sys.stdin)\n"
                "print(json.dumps({'handled': data['reply_to_message_id'] == 321, 'accepted': True}))\n"
            )
            msg = SimpleNamespace(chat=SimpleNamespace(id=123, type='private'),
                                  from_user=SimpleNamespace(id=123), sender_chat=None,
                                  reply_to_message=SimpleNamespace(message_id=321),
                                  text='test', forward_origin=None)
            update = SimpleNamespace(message=msg, edited_message=None)
            context = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))
            connector = Telegram()
            with patch.dict(os.environ, PYGDO_TELEGRAM_REPLY_SCRIPT=str(script),
                            PYGDO_TELEGRAM_REPLY_USER_ID='123'):
                self.assertTrue(await connector.handle_private_reply(update, context))
                msg.reply_to_message.message_id = 999
                self.assertFalse(await connector.handle_private_reply(update, context))
                msg.chat.id = 999
                with patch('asyncio.create_subprocess_exec') as launch:
                    self.assertFalse(await connector.handle_private_reply(update, context))
                    launch.assert_not_called()
            context.bot.send_message.assert_awaited_once()
