import asyncio
import json
import os
import sys
from pathlib import Path
import time

from telegram._update import Update
from telegram.constants import ChatType, ChatMemberStatus, ParseMode
from telegram.error import ChatMigrated
from telegram.ext import ApplicationBuilder, ChatMemberHandler, MessageHandler, ContextTypes

from gdo.base.Application import Application
from gdo.base.Logger import Logger
from gdo.base.Message import Message
from gdo.base.Render import Mode
from gdo.base.Util import Strings, module_config_value
from gdo.core.Connector import Connector
from gdo.core.GDO_Permission import GDO_Permission
from gdo.core.GDO_User import GDO_User
from gdo.core.GDO_UserPermission import GDO_UserPermission
from gdo.core.GDT_UserType import GDT_UserType
from gdo.core.GDO_File import GDO_File
from gdo.telegram.connector.TelegramThread import TelegramThread

class Telegram(Connector):
    _application: any
    _thread: TelegramThread

    def _require_application(self):
        application = getattr(self, '_application', None)
        if application is None:
            raise RuntimeError('Telegram is disconnected; no message was sent.')
        return application

    def migrate_group_id(self, old_id, new_id):
        """Keep the existing channel and its settings when Telegram changes its ID."""
        old_id, new_id = str(old_id), str(new_id)
        old = self._server.get_channel_by_name(old_id)
        new = self._server.get_channel_by_name(new_id)
        if not old:
            return False
        if new and new.get_id() != old.get_id():
            Logger.warning('Telegram group ID migration conflict; manual reconciliation required.')
            return False
        old.save_val('chan_name', new_id)
        if self._server._channels.get(old_id) is old:
            self._server._channels.pop(old_id)
            self._server._channels[new_id] = old
        Logger.message('Fixed a Telegram group ID after migration.')
        return True

    def render_user_connect_help(self) -> str:
        dog = module_config_value('telegram', 'telegram_user_name')
        return f'<a href="https://t.me/{dog}">t.me/{dog}</a>'

    def get_render_mode(self) -> Mode:
        return Mode.render_telegram

    def gdo_needs_authentication(self) -> bool:
        return False

    @staticmethod
    def is_channel_chat(chat_type: str) -> bool:
        return chat_type in (ChatType.CHANNEL, ChatType.SUPERGROUP, ChatType.GROUP)

    @staticmethod
    def text_or_none(text: str | None) -> str | None:
        return text.replace('—', '--') if text is not None else None

    @staticmethod
    def user_displayname(user) -> str:
        """Prefer Telegram's human-visible name over its stable numeric ID."""
        return user.username or user.full_name or str(user.id)

    @staticmethod
    def is_chat_member(member) -> bool:
        """Whether a Telegram ChatMember currently belongs to its chat."""
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        ) or (
            member.status == ChatMemberStatus.RESTRICTED and
            bool(getattr(member, 'is_member', False))
        )

    @staticmethod
    def image_attachment(msg):
        """Return Telegram image metadata for a photo or image document."""
        if msg.photo:
            photo = msg.photo[-1]
            return photo.file_id, photo.file_unique_id, f'telegram-{photo.file_unique_id}.jpg', photo.file_size or 0
        document = msg.document
        if document and (document.mime_type or '').startswith('image/'):
            name = document.file_name or f'telegram-{document.file_unique_id}.image'
            return document.file_id, document.file_unique_id, name, document.file_size or 0
        return None

    async def store_image(self, attachment, context: ContextTypes.DEFAULT_TYPE) -> GDO_File:
        from gdo.telegram.module_telegram import module_telegram

        file_id, unique_id, filename, size = attachment
        if size > module_telegram.instance().cfg_image_max_bytes():
            raise ValueError('Telegram image exceeds the configured size limit.')
        directory = Path(Application.temp_path('telegram/images'))
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f'{time.time_ns()}-{unique_id}'
        remote = await context.bot.get_file(file_id)
        await remote.download_to_drive(custom_path=str(target))
        file = GDO_File.from_path(str(target), delete=True)
        file.set_val('file_name', filename)
        return file.insert()

    @staticmethod
    def image_notice(file: GDO_File, caption: str | None) -> str:
        prefix = caption.strip() + '\n' if caption else ''
        # IBDES is consumed locally by Mira.  Give that consumer an explicit
        # local-media link, rather than a Telegram API URL containing the bot
        # credential or a public download URL.  The file record remains useful
        # for ordinary PyGDO tooling, while file:// lets the receiver inspect
        # exactly this downloaded image.
        return f'{prefix}[Telegram image received: file://{file.get_path()} ({file.get_name()}, file #{file.get_id()})]'

    async def gdo_connect(self) -> bool:
        from gdo.telegram.module_telegram import module_telegram
        mod = module_telegram.instance()
        token = mod.cfg_api_key()
        Logger.debug('Connecting to Telegram.')
        self._application = ApplicationBuilder().token(token).build()
        handler = MessageHandler(None, self.handle_telegram_message)
        self._application.add_handler(handler)
        self._application.add_handler(ChatMemberHandler(
            self.handle_telegram_member,
            ChatMemberHandler.CHAT_MEMBER,
        ))
        self._thread = TelegramThread(self)
        self._connected = True
        task = asyncio.create_task(self._thread.run(), name="Telegram")
        Application.TASKS.append(task)
        return True

    async def handle_telegram_member(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Reflect Telegram group join/leave updates in the local channel roster."""
        change = update.chat_member
        if not change or not self.is_channel_chat(change.chat.type):
            return
        try:
            await self.get_or_create_dog(change.chat._bot)
            telegram_user = change.new_chat_member.user
            displayname = self.user_displayname(telegram_user)
            user = await self._server.get_or_create_user(str(telegram_user.id), displayname)
            if user.get_displayname() != displayname:
                user.save_val('user_displayname', displayname)
            channel = self._server.get_or_create_channel(str(change.chat.id), change.chat.title)
            was_member = self.is_chat_member(change.old_chat_member)
            is_member = self.is_chat_member(change.new_chat_member)
            if not was_member and is_member:
                await self._server.on_user_joined(user, channel)
                await channel.on_user_joined(user)
            elif was_member and not is_member:
                await channel.on_user_left(user)
        except Exception as ex:
            Logger.exception(ex)

    async def handle_private_reply(self, update, context):
        script = os.environ.get("PYGDO_TELEGRAM_REPLY_SCRIPT")
        owner = os.environ.get("PYGDO_TELEGRAM_REPLY_USER_ID")
        msg = update.message
        if not script or not owner or not msg or update.edited_message:
            return False
        if (msg.chat.type != ChatType.PRIVATE or not msg.from_user or msg.sender_chat
                or str(msg.from_user.id) != owner or msg.chat.id != msg.from_user.id
                or not msg.reply_to_message or not msg.text or msg.forward_origin):
            return False
        path = Path(script)
        if not path.is_absolute() or not path.is_file():
            return False
        payload = dict(sender_id=msg.from_user.id, chat_id=msg.chat.id, chat_type="private",
                       text=msg.text, reply_to_message_id=msg.reply_to_message.message_id,
                       forwarded=False, edited=False)
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable, str(path), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            output, _ = await asyncio.wait_for(process.communicate(json.dumps(payload).encode()), 3)
            result = json.loads(output) if process.returncode == 0 else None
        except (OSError, ValueError, asyncio.TimeoutError):
            Logger.error("Private Telegram reply bridge unavailable")
            return False
        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

        if not isinstance(result, dict) or result.get("handled") is not True:
            return False
        if result.get("kind") == "callback_approval":
            answer = ("Rückruf freigegeben; er wird nacheinander über die freie Telefonleitung ausgeführt."
                      if result.get("approved") else "Rückruf abgelehnt; es wird nicht angerufen.")
        elif result.get("reason") == "approval_word":
            answer = "Für diesen Rückruf bitte genau FREIGEBEN oder ABLEHNEN antworten."
        else:
            answer = ("Deine Antwort ist für das laufende Telefonat hinterlegt."
                      if result.get("accepted") else
                      "Diese Telefonanfrage ist nicht mehr offen oder die Antwort ist zu lang. "
                      "Bitte die Rückfrage in einem neuen Gespräch erneut stellen.")
        await context.bot.send_message(chat_id=msg.chat.id, text=answer)
        return True

    async def handle_telegram_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = update.edited_message or update.message
        if not msg:
            Logger.error("OOPS")
            return
        try:
            Application.tick()
            Application.mode(Mode.render_telegram)
            chat = msg.chat
            if msg.migrate_to_chat_id:
                self.migrate_group_id(chat.id, msg.migrate_to_chat_id)
                return
            if msg.migrate_from_chat_id:
                self.migrate_group_id(msg.migrate_from_chat_id, chat.id)
                return
            await self.get_or_create_dog(chat._bot)
            usr = msg.from_user
            if await self.handle_private_reply(update, context):
                return
            if usr is None:
                return  # A channel-origin message has no verified user sender.
            displayname = self.user_displayname(usr)
            user = await self._server.get_or_create_user(str(usr.id), displayname)
            # Existing Telegram accounts used to fall back to their numeric
            # ID when no @username was set. Refresh that visible name as soon
            # as Telegram gives us the sender's normal display name.
            if user.get_displayname() != displayname:
                user.save_val('user_displayname', displayname)
            Application.set_current_user(user)
            attachment = self.image_attachment(msg)
            if attachment:
                file = await self.store_image(attachment, context)
                text = self.image_notice(file, self.text_or_none(msg.caption))
            else:
                text = self.text_or_none(msg.text)
            if text is None:
                return
            Logger.debug(f"Telegram: {usr.username} >> {text}")
            message = Message(text, Mode.render_telegram)
            message._telegram_origin = dict(bot_id=context.bot.id, chat_id=chat.id,
                                            message_id=msg.message_id, update_id=update.update_id)
            message.env_server(self._server)
            message.env_user(user, True)
            # Anonymous admin/channel messages can carry Telegram's synthetic
            # sender; never treat them as an authenticated user identity.
            message.platform_identity(usr.id, trusted=msg.sender_chat is None)
            channel = None
            if self.is_channel_chat(chat.type):
                channel = self._server.get_or_create_channel(str(chat.id), chat.title)
                message.env_channel(channel)
            # Telegram does not supply a full member snapshot to ordinary
            # bots, but every received message is authoritative evidence that
            # this user is presently reachable through this connector.
            await self._server.on_user_joined(user, channel)
            if channel:
                await channel.on_user_joined(user)
            await message.execute()

        except Exception as ex:
            Logger.exception(ex)
            await context.bot.send_message(chat_id=msg.chat.id, text=str(ex), parse_mode='HTML')

    async def gdo_send_to_channel(self, message: Message):
        text = message._result
        channel = message._env_channel
        Logger.debug(f"{channel.render_name()} << {text}")
        # prefix = f'{message._env_user.render_name()}: ' if not message._thread_user else ''
        # text = f"{prefix}{text}"
        reply_to = message._env_reply_to if message.wants_sender_prefix() else None
        await self.send_to_chat(channel.get_name(), text, reply_to)

    async def gdo_send_to_user(self, message: Message, notice: bool=False):
        text = message._result
        user = message._env_user
        Logger.debug(f"{user.render_name()} << {text}")
        await self.send_to_chat(user.get_name(), text, message._env_reply_to)

    async def send_to_chat(self, chat_id: str, text: str, reply_to: 'GDO_User'):
        application = self._require_application()
        # IPC and scheduled output originate from the internal System account.
        # It is a routing identity, not a conversational participant, so do
        # not expose its technical name as a Telegram reply prefix.
        reply_name = None if reply_to is None or reply_to.is_system() else reply_to.get_displayname()
        lrt = 0 if reply_name is None else len(reply_name) + 2
        chunks = Strings.split_boundary(text, 4096 - lrt)
        for chunk in chunks:
            if reply_name:
                chunk = f"{reply_name}: {chunk}"
            try:
                await application.bot.send_message(chat_id=int(chat_id), parse_mode=ParseMode.HTML, text=chunk)
            except ChatMigrated as error:
                self.migrate_group_id(chat_id, error.new_chat_id)
                raise

    async def send_image_to_chat(self, chat_id: str, file: GDO_File, caption: str = ''):
        application = self._require_application()
        if not file.is_image():
            raise ValueError('Only image files can be sent through Telegram.')
        with open(file.get_path(), 'rb') as handle:
            await application.bot.send_photo(chat_id=int(chat_id), photo=handle,
                                                   caption=caption or None, parse_mode=ParseMode.HTML)

    async def get_or_create_dog(self, bot) -> GDO_User:
        from gdo.telegram.module_telegram import module_telegram
        mod = module_telegram.instance()
        user = await self._server.get_or_create_user(str(bot.id), bot.username)
        user.save_val('user_type', GDT_UserType.CHAPPY)
        await GDO_UserPermission.grant(user, GDO_Permission.ADMIN)
        await GDO_UserPermission.grant(user, GDO_Permission.STAFF)
        await mod.save_config_val('telegram_bot', user.get_id())
        return user

    def gdo_get_dog_user(self) -> GDO_User:
        from gdo.telegram.module_telegram import module_telegram
        return module_telegram.instance().cfg_bot()
